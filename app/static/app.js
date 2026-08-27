/* The dashboard's only client-side code, and it is deliberately tiny.
 *
 * Three jobs: open the menu on a phone, reveal sections as they enter the
 * viewport, and ask before anything destructive.
 *
 * There is NO polling, no websocket and no server-sent events here, and none
 * should be added. This app produces one new result a morning; a reload is the
 * refresh mechanism. Live updating would be moving parts with nothing to carry.
 */

(function () {
  "use strict";

  /* --- the fluid island nav: hamburger to X ------------------------------ */
  var nav = document.querySelector(".nav");
  var toggle = nav && nav.querySelector(".nav-toggle");
  if (nav && toggle) {
    toggle.addEventListener("click", function () {
      var open = nav.getAttribute("data-open") === "true";
      nav.setAttribute("data-open", open ? "false" : "true");
      toggle.setAttribute("aria-expanded", open ? "false" : "true");
    });
  }

  /* --- entry animation --------------------------------------------------- */
  var reveals = document.querySelectorAll(".reveal");
  var reduced =
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  if (reduced || !("IntersectionObserver" in window)) {
    // No observer, or the reader asked for stillness: show everything at once.
    // A page whose content depends on an animation running is a broken page.
    for (var i = 0; i < reveals.length; i++) reveals[i].classList.add("shown");
  } else {
    // IntersectionObserver, never a scroll listener: a scroll handler reflows
    // continuously and wrecks frame rate on a phone.
    var observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          var el = entry.target;
          var delay = parseInt(el.getAttribute("data-delay") || "0", 10);
          window.setTimeout(function () {
            el.classList.add("shown");
          }, delay);
          observer.unobserve(el);
        });
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.04 }
    );
    for (var j = 0; j < reveals.length; j++) observer.observe(reveals[j]);

    // Anything already on screen at load reveals immediately rather than
    // waiting for a scroll that may never come on a short page.
    window.setTimeout(function () {
      for (var k = 0; k < reveals.length; k++) {
        var box = reveals[k].getBoundingClientRect();
        if (box.top < window.innerHeight) reveals[k].classList.add("shown");
      }
    }, 60);
  }

  /* --- confirm before anything destructive ------------------------------- */
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var question = form.getAttribute("data-confirm");
    if (question && !window.confirm(question)) {
      event.preventDefault();
      return;
    }
    // A scan takes a couple of seconds and a double-click would be a second
    // scan request; disabling the button is cheaper than explaining the 409.
    var button = form.querySelector('button[type="submit"]');
    if (button && form.getAttribute("data-busy")) {
      button.classList.add("disabled");
      button.textContent = form.getAttribute("data-busy");
    }
  });
})();
