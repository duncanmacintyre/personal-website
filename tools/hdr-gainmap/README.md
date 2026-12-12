# HDR gain-map rebuilds

Photos' JPEG exports of some HDR photos lose part of the original: highlights
are clipped at about 1,000 nits and colours come out less saturated. For those
photos, `hdr-gainmap.py` builds the gallery JPEG from the JPEG XL original
instead, keeping the full HDR range and the original colours.

## Photos rebuilt this way

The gallery numbers below are as of 2026-12-12. If the order changes on a
re-export, renumber them here.

| Gallery photo | Caption | Original from Photos |
|---|---|---|
| 2 | Mist and sunlight on Maquin. | 59451E6D-4A0D-4856-9E44-479579715520.jxl |
| 33 | West Coast beach. | 7C678217-C711-4375-ADCD-DCFE22BCFCAB.jxl |
| 38 | Life in the bog. | 7314C736-F41B-4B06-9081-B056F58255B3.jxl |
| 39 | Ocean and sunlight greet each other again. | D4F1938B-4D62-4F0F-A2AD-EE098CA5E2BA.jxl |

## After re-exporting the gallery from Photos

Re-exporting overwrites these photos with Photos' versions, so rebuild them
before running `tools/build-gallery.py`:

1. Get the photo's HDR JPEG XL original (the files above), and keep it
   outside the repository.
2. From the repository root, run for each photo:

   ```
   python3 tools/hdr-gainmap/hdr-gainmap.py ORIGINAL.jxl \
       "photography/photos/photogallery - N.jpeg" \
       "photography/photos/photogallery - N.jpeg"
   ```

   The export supplies the size, caption and colour profile, and is then
   replaced by the rebuild.
3. Run `python3 tools/build-gallery.py`.

## What the script makes

- **HDR:** the original in linear light, with SDR white at 203 nits
  (ITU-R BT.2408), resized with Lanczos-3 from a 16-bit decode. The headroom is
  the content's own peak (up to about 16×), so on screens with less headroom
  the browser or OS scales the highlights down.
- **SDR base:** Photos' own SDR tone curve (`sdr-curve.txt`, measured from its
  exports), Display P3, JPEG quality 93, no chroma subsampling. On SDR screens
  these photos look very close to Photos' exports.
- **Gain map:** three channels at full resolution, with ISO 21496-1 metadata
  (Safari 26+, Chrome, macOS) and Adobe's hdrgm XMP (older readers).
- **Metadata:** the caption only. No GPS or other EXIF.

The files are about 1.5–1.7 times the size of Photos' exports.

Needs Python 3 with numpy, plus Homebrew's `jpeg-xl`, `jpeg-turbo` and
`exiftool`.
