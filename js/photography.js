// Photography viewer. The page works without this script: the first photo
// is shown and every thumbnail links to its full-size photo. This script
// turns the thumbnails into a viewer: clicking one, the side arrows or the
// left/right arrow keys (Home/End for the ends) change the photo in place,
// and the address (#n) names the photo shown, so it can be linked to.
(function () {
  "use strict";
  var links = Array.prototype.slice.call(document.querySelectorAll(".strip a"));
  var frame = document.querySelector(".frame");
  var cap = document.querySelector(".cap");
  var count = document.querySelector(".count");
  if (!links.length || !frame) return;
  var n = links.length;
  var current = 0;

  function show(i, focusThumb) {
    current = (i + n) % n;
    var a = links[current];
    var thumb = a.querySelector("img");
    var img = document.createElement("img");
    img.src = a.getAttribute("href");
    img.width = thumb.width;
    img.height = thumb.height;
    img.alt = a.dataset.alt;
    frame.replaceChildren(img);
    cap.textContent = a.dataset.caption || "";
    count.textContent = (current + 1) + " of " + n;
    links.forEach(function (l, j) { l.setAttribute("aria-current", j === current ? "true" : "false"); });
    a.scrollIntoView({ block: "nearest", inline: "center" });
    if (focusThumb) a.focus({ preventScroll: true });
    history.replaceState(null, "", "#" + (current + 1));
    // Fetch the next photo now, so stepping forward is instant.
    new Image().src = links[(current + 1) % n].getAttribute("href");
  }

  links.forEach(function (a, i) {
    a.addEventListener("click", function (e) {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;  // Let new-tab clicks through.
      e.preventDefault();
      show(i);
    });
  });
  document.querySelector(".prev").hidden = false;
  document.querySelector(".next").hidden = false;
  document.querySelector(".prev").addEventListener("click", function () { show(current - 1); });
  document.querySelector(".next").addEventListener("click", function () { show(current + 1); });
  document.addEventListener("keydown", function (e) {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    var inStrip = document.activeElement && document.activeElement.closest && document.activeElement.closest(".strip");
    if (e.key === "ArrowLeft") { e.preventDefault(); show(current - 1, inStrip); }
    else if (e.key === "ArrowRight") { e.preventDefault(); show(current + 1, inStrip); }
    else if (e.key === "Home") { e.preventDefault(); show(0, inStrip); }
    else if (e.key === "End") { e.preventDefault(); show(n - 1, inStrip); }
  });

  var start = parseInt(location.hash.slice(1), 10);
  show(start >= 1 && start <= n ? start - 1 : 0);
})();
