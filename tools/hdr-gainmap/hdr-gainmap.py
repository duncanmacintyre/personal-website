#!/usr/bin/env python3
"""Rebuild a gallery photo as an HDR gain-map JPEG from its JPEG XL original.

    python3 tools/hdr-gainmap/hdr-gainmap.py ORIGINAL.jxl EXPORT.jpeg OUT.jpeg

ORIGINAL.jxl is the PQ HDR master (Display P3 or Rec. 2100 primaries).
EXPORT.jpeg is Photos' export of the same photo ("photogallery - N.jpeg"); it
supplies the output size, the caption and the Display P3 ICC profile. OUT may
be the export's own path: it is read in full before anything is written.

The result, unlike Photos' export, keeps the JXL's full highlights and
colours (see README.md):
  - HDR rendition: the JXL in linear light (1.0 = 203 nits, BT.2408 SDR
    white), resized with Lanczos-3 from a 16-bit decode, with an anti-ringing
    clamp. Headroom is set from the content's peak.
  - SDR base: Photos' own SDR tone curve (sdr-curve.txt, measured from its
    exports), applied to luminance so colours keep their chromaticity;
    Display P3, quality 93, 4:4:4.
  - Gain map: three channels, full resolution, quality 90, in the base's
    colour space, with ISO 21496-1 and Adobe hdrgm metadata.
  - Metadata: EXIF ImageDescription and XMP dc:description (the caption)
    only; no GPS or anything else.

Needs numpy, djxl (Homebrew: jpeg-xl), cjpeg and djpeg (jpeg-turbo) and
exiftool. Uses about 3 GB of memory for a 48-megapixel original.
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SDR_WHITE = 203.0  # nits (ITU-R BT.2408)
BASE_Q, GM_Q = 93, 90
K = 1 / 64  # SDR and HDR offsets in the gain-map formula (libultrahdr's default)
D = 1 << 20  # denominator of every ISO 21496-1 fraction
ISO = b'urn:iso:std:iso:ts:21496:-1\0'


def tool(name):
    for p in (shutil.which(name), f'/opt/homebrew/opt/jpeg-turbo/bin/{name}'):
        if p and os.path.exists(p):
            return p
    sys.exit(f'{name} not found')


# Colour ---------------------------------------------------------------------

M1 = 2610 / 16384; M2 = 2523 / 4096 * 128
C1 = 3424 / 4096; C2 = 2413 / 4096 * 32; C3 = 2392 / 4096 * 32


def pq_eotf(e):
    """PQ signal in [0, 1] -> nits."""
    p = np.power(np.clip(e, 0, 1), 1 / M2)
    return 10000 * np.power(np.maximum(p - C1, 0) / (C2 - C3 * p), 1 / M1)


def srgb_to_lin(v):
    return np.where(v <= 0.04045, v / 12.92, np.power((v + 0.055) / 1.055, 2.4))


def lin_to_srgb(v):
    v = np.clip(v, 0, 1)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * np.power(v, 1 / 2.4) - 0.055)


def rgb2xyz(prim):
    (xr, yr), (xg, yg), (xb, yb) = prim
    wx, wy = 0.3127, 0.3290  # D65
    P = np.array([[xr / yr, xg / yg, xb / yb], [1, 1, 1],
                  [(1 - xr - yr) / yr, (1 - xg - yg) / yg, (1 - xb - yb) / yb]])
    return P * np.linalg.solve(P, np.array([wx / wy, 1, (1 - wx - wy) / wy]))


P3_TO_XYZ = rgb2xyz(((0.680, 0.320), (0.265, 0.690), (0.150, 0.060)))
BT2020_TO_P3 = np.linalg.solve(P3_TO_XYZ, rgb2xyz(((0.708, 0.292), (0.170, 0.797), (0.131, 0.046))))
Yw = P3_TO_XYZ[1].astype(np.float32)


# PPM I/O and the codecs -------------------------------------------------------

def read_ppm(path):
    data = open(path, 'rb').read()
    parts = data.split(maxsplit=4)
    assert parts[0] in (b'P6', b'P5')
    nc = 3 if parts[0] == b'P6' else 1
    w, h, mx = int(parts[1]), int(parts[2]), int(parts[3])
    off = len(data) - w * h * nc * (2 if mx > 255 else 1)
    a = np.frombuffer(data, dtype='>u2' if mx > 255 else 'u1', offset=off).reshape(h, w, nc)
    return a.astype(np.float32) / mx


def cjpeg(tmp, rgb8, q, icc=None, sample='1x1'):
    p = os.path.join(tmp, 'enc.ppm')
    a = np.ascontiguousarray(rgb8, dtype=np.uint8)
    with open(p, 'wb') as f:
        f.write(b'P6\n%d %d\n255\n' % (a.shape[1], a.shape[0])); f.write(a.tobytes())
    cmd = [tool('cjpeg'), '-quality', str(q), '-sample', sample, '-optimize']
    if icc:
        cmd += ['-icc', icc]
    return subprocess.run(cmd + [p], capture_output=True, check=True).stdout


def djpeg(tmp, jpeg):
    p = os.path.join(tmp, 'dec.ppm')
    open(p, 'wb').write(subprocess.run([tool('djpeg'), '-pnm'], input=jpeg, capture_output=True, check=True).stdout)
    return read_ppm(p)


# Resizing in linear light ---------------------------------------------------

def lanczos_weights(n_in, n_out, a=3):
    scale = n_in / n_out
    support = a * max(scale, 1.0)
    centres = (np.arange(n_out) + 0.5) * scale - 0.5
    left = np.floor(centres - support).astype(int) + 1
    idx = left[:, None] + np.arange(int(np.ceil(2 * support)) + 1)[None, :]
    x = (idx - centres[:, None]) / max(scale, 1.0)
    w = np.sinc(x) * np.sinc(x / a) * (np.abs(x) < a)
    w /= w.sum(axis=1, keepdims=True)
    return np.clip(idx, 0, n_in - 1), w.astype(np.float32)


def resize_axis(img, n_out, axis):
    idx, w = lanczos_weights(img.shape[axis], n_out)
    out = None
    for k in range(idx.shape[1]):
        shape = [1] * img.ndim; shape[axis] = n_out
        term = np.take(img, idx[:, k], axis=axis) * w[:, k].reshape(shape)
        out = term if out is None else out + term
    return out


def envelope_axis(img, n_out, axis, fn):
    n_in = img.shape[axis]; scale = n_in / n_out
    win = max(int(np.ceil(2 * scale)), 2)
    pad = [(0, 0)] * img.ndim; pad[axis] = (win // 2, win - 1 - win // 2)
    v = np.lib.stride_tricks.sliding_window_view(np.pad(img, pad, mode='edge'), win, axis=axis)
    centres = np.clip(np.round((np.arange(n_out) + 0.5) * scale - 0.5).astype(int), 0, n_in - 1)
    return fn(np.take(v, centres, axis=axis), axis=-1)


def resize_antiring(img, w_out, h_out):
    """Lanczos-3, clamped per channel to the min/max of the source pixels under
    each output pixel (about twice the scale factor wide), so bright highlights
    don't ring into negative values."""
    r = resize_axis(resize_axis(img, h_out, 0), w_out, 1)
    lo = envelope_axis(envelope_axis(img, h_out, 0, np.min), w_out, 1, np.min)
    hi = envelope_axis(envelope_axis(img, h_out, 0, np.max), w_out, 1, np.max)
    return np.clip(r, lo, hi)


# SDR base -------------------------------------------------------------------

_cx, _cy = np.loadtxt(os.path.join(HERE, 'sdr-curve.txt')).T
_lx = np.log(np.concatenate([_cx, [8.0, 64.0]]))  # extended: reaches 1.0 at 8x
_ly = np.log(np.concatenate([_cy, [1.0, 1.0]]))


def tone(x):
    x = np.maximum(x, 1e-9)
    return np.where(x < _cx[0], x * _cy[0] / _cx[0], np.exp(np.interp(np.log(x), _lx, _ly)))


def sdr_from_hdr(hdr):
    """Photos' luminance tone curve, applied as a common scale to R, G and B;
    pixels whose largest channel still exceeds 1 are scaled down to fit."""
    Y = hdr @ Yw
    sdr = hdr * (tone(Y) / np.maximum(Y, 1e-9))[..., None]
    return np.clip(sdr / np.maximum(sdr.max(axis=2, keepdims=True), 1.0), 0, 1)


# JPEG container -------------------------------------------------------------

def segments(b):
    """(offset, marker, payload) for each segment of the JPEG at b[0], up to SOS."""
    i = 2; out = []
    while True:
        m = b[i + 1]
        L = struct.unpack('>H', b[i + 2:i + 4])[0]
        out.append((i, m, b[i + 4:i + 2 + L]))
        if m == 0xDA:
            return out
        i += 2 + L


def seg(marker, payload):
    assert len(payload) + 2 < 65536
    return bytes([0xFF, marker]) + struct.pack('>H', len(payload) + 2) + payload


def body(jpeg):
    """cjpeg's segments after SOI, minus JFIF; returns (ICC segments, rest)."""
    out = icc = b''
    for off, m, p in segments(jpeg):
        if m == 0xE0 and p.startswith(b'JFIF'):
            continue
        if m == 0xE2 and p.startswith(b'ICC_PROFILE'):
            icc += seg(m, p); continue
        if m == 0xDA:
            return icc, out + jpeg[off:]
        out += seg(m, p)


def frac(v):
    return int(round(v * D))


def iso_metadata(md):
    """ISO 21496-1 gain-map metadata, separate-denominator form (Apple rejects
    the common-denominator form). Flags: multichannel, use base colour space."""
    b = struct.pack('>HHB', 0, 0, 0x80 | 0x40)
    b += struct.pack('>IIII', frac(md['base_headroom']), D, frac(md['alt_headroom']), D)
    for c in md['channels']:
        b += struct.pack('>iIiIIIiIiI', frac(c['min']), D, frac(c['max']), D, frac(c['gamma']), D,
                         frac(c['base_off']), D, frac(c['alt_off']), D)
    return ISO + b


XMP_HEAD = ('<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:hdrgm="http://ns.adobe.com/hdr-gain-map/1.0/" ')


def xmp_gainmap(md):
    def seq(k):
        return '<rdf:Seq>' + ''.join(f'<rdf:li>{c[k]:.6f}</rdf:li>' for c in md['channels']) + '</rdf:Seq>'
    s = (XMP_HEAD + f'hdrgm:Version="1.0" hdrgm:BaseRenditionIsHDR="False" '
         f'hdrgm:HDRCapacityMin="{md["base_headroom"]:.6f}" hdrgm:HDRCapacityMax="{md["alt_headroom"]:.6f}">'
         f'<hdrgm:GainMapMin>{seq("min")}</hdrgm:GainMapMin><hdrgm:GainMapMax>{seq("max")}</hdrgm:GainMapMax>'
         f'<hdrgm:Gamma>{seq("gamma")}</hdrgm:Gamma><hdrgm:OffsetSDR>{seq("base_off")}</hdrgm:OffsetSDR>'
         f'<hdrgm:OffsetHDR>{seq("alt_off")}</hdrgm:OffsetHDR></rdf:Description></rdf:RDF></x:xmpmeta>')
    return b'http://ns.adobe.com/xap/1.0/\0' + s.encode()


def xmp_primary(gm_len, caption):
    esc = caption.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')
    desc = (f'<dc:description><rdf:Alt><rdf:li xml:lang="x-default">{esc}</rdf:li></rdf:Alt></dc:description>'
            if caption else '')
    s = (XMP_HEAD + 'xmlns:Container="http://ns.google.com/photos/1.0/container/" '
         'xmlns:Item="http://ns.google.com/photos/1.0/container/item/" xmlns:dc="http://purl.org/dc/elements/1.1/" '
         'hdrgm:Version="1.0"><Container:Directory><rdf:Seq>'
         '<rdf:li rdf:parseType="Resource"><Container:Item Item:Semantic="Primary" Item:Mime="image/jpeg"/></rdf:li>'
         f'<rdf:li rdf:parseType="Resource"><Container:Item Item:Semantic="GainMap" Item:Mime="image/jpeg" Item:Length="{gm_len}"/></rdf:li>'
         f'</rdf:Seq></Container:Directory>{desc}</rdf:Description></rdf:RDF></x:xmpmeta>')
    return b'http://ns.adobe.com/xap/1.0/\0' + s.encode()


def exif(caption):
    """Big-endian EXIF with only IFD0 ImageDescription."""
    if not caption:
        return b''
    txt = caption.encode('utf-8') + b'\0'
    ifd = struct.pack('>H', 1) + struct.pack('>HHII', 0x010E, 2, len(txt), 8 + 2 + 12 + 4) + struct.pack('>I', 0)
    return seg(0xE1, b'Exif\0\0MM\0\x2a' + struct.pack('>I', 8) + ifd + txt)


def mpf(primary_len, gm_len, gm_offset):
    """CIPA Multi-Picture Format index: primary image plus the gain map."""
    ifd = struct.pack('>H', 3)
    ifd += struct.pack('>HHI', 0xB000, 7, 4) + b'0100'
    ifd += struct.pack('>HHII', 0xB001, 4, 1, 2)
    ifd += struct.pack('>HHII', 0xB002, 7, 32, 8 + 2 + 36 + 4)
    ifd += struct.pack('>I', 0)
    ents = struct.pack('>IIIHH', 0x030000, primary_len, 0, 0, 0) + struct.pack('>IIIHH', 0, gm_len, gm_offset, 0, 0)
    return b'MPF\0MM\0\x2a' + struct.pack('>I', 8) + ifd + ents


# Main -------------------------------------------------------------------------

def exiftool(*args):
    return subprocess.run(['exiftool', *args], capture_output=True, check=True).stdout


def main(jxl, export, out):
    with tempfile.TemporaryDirectory() as tmp:
        # From the export: size, caption, ICC profile.
        w, h = (int(v) for v in exiftool('-s3', '-ImageWidth', '-ImageHeight', export).split())
        caption = exiftool('-s3', '-ImageDescription', export).decode('utf-8').rstrip('\n')
        icc = os.path.join(tmp, 'p3.icc')
        open(icc, 'wb').write(exiftool('-b', '-ICC_Profile', export))
        assert exiftool('-s3', '-ProfileDescription', export).strip() == b'Display P3', 'export is not Display P3'

        # HDR rendition: 16-bit decode, PQ -> nits, Rec. 2020 -> P3, resize.
        info = subprocess.run(['jxlinfo', jxl], capture_output=True, text=True, check=True).stdout
        assert 'Transfer function: PQ' in info, 'not a PQ JXL'
        src = os.path.join(tmp, 'src.ppm')
        subprocess.run(['djxl', '--bits_per_sample=16', jxl, src], capture_output=True, check=True)
        nits = pq_eotf(read_ppm(src)).astype(np.float32)
        os.remove(src)
        if 'Primaries: Rec.2100' in info or 'Primaries: Rec.2020' in info:
            nits = nits @ BT2020_TO_P3.T.astype(np.float32)
        else:
            assert 'Primaries: P3' in info, 'unexpected primaries'
        hdr = np.maximum(resize_antiring(nits, w, h), 0).astype(np.float32) / SDR_WHITE
        del nits

        # SDR base, then the gain map against the base as decoders will see it.
        sdr = sdr_from_hdr(hdr)
        base_jpg = cjpeg(tmp, np.round(lin_to_srgb(sdr) * 255), BASE_Q, icc)
        base_dec = srgb_to_lin(djpeg(tmp, base_jpg))
        G = np.log2((np.maximum(hdr, 0) + K) / (np.maximum(base_dec, 0) + K))
        gmin = np.percentile(G.reshape(-1, 3), 0.001, axis=0)  # ignore a handful of outliers
        gmax = G.reshape(-1, 3).max(axis=0)
        peak = float(hdr.max())
        md = dict(base_headroom=0.0, alt_headroom=frac(np.log2(peak)) / D,
                  channels=[{k: frac(v) / D for k, v in dict(min=gmin[c], max=gmax[c], gamma=1.0,
                                                               base_off=K, alt_off=K).items()} for c in range(3)])
        enc = np.empty_like(G)
        for c, ch in enumerate(md['channels']):
            enc[..., c] = np.clip((G[..., c] - ch['min']) / (ch['max'] - ch['min']), 0, 1)
        gm_jpg = cjpeg(tmp, np.round(enc * 255), GM_Q, sample='2x2')

    # Assemble: primary (EXIF, XMP, ICC, ISO version, MPF, base) + gain map.
    gm = b'\xff\xd8' + seg(0xE1, xmp_gainmap(md)) + seg(0xE2, iso_metadata(md)) + body(gm_jpg)[1]
    icc_seg, base_body = body(base_jpg)
    head = (b'\xff\xd8' + exif(caption) + seg(0xE1, xmp_primary(len(gm), caption)) + icc_seg
            + seg(0xE2, ISO + struct.pack('>HH', 0, 0)))
    mpf_len = 4 + len(mpf(0, 0, 0))
    mpf_tiff_pos = len(head) + 8  # FFE2, length, "MPF\0"
    primary_len = len(head) + mpf_len + len(base_body)
    primary = head + seg(0xE2, mpf(primary_len, len(gm), primary_len - mpf_tiff_pos)) + base_body
    assert len(primary) == primary_len
    open(out, 'wb').write(primary + gm)
    print(f'{out}: {w}x{h}, peak {peak * SDR_WHITE:.0f} nits (headroom {2 ** md["alt_headroom"]:.2f}x), '
          f'{len(primary) + len(gm):,} bytes')


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
