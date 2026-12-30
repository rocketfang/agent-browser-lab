// Instrument the fixture from the page itself. The driver still has to click the original SKU.
(() => {
  const marker = document.createElement('div');
  marker.hidden = true;
  marker.innerHTML = '<output id="geometry"></output><output id="hit"></output>';
  document.body.appendChild(marker);
  document.addEventListener('click', event => {
    const panel = document.querySelector('.scroll');
    const wanted = document.getElementById('edit-' + document.getElementById('job').textContent);
    if (!wanted) return;
    function measure() {
      const b = wanted.getBoundingClientRect();
      const p = panel.getBoundingClientRect();
      const x = b.left + b.width / 2, y = b.top + b.height / 2;
      return [Math.round(y), Math.round(p.top), Math.round(p.bottom), Math.round(panel.scrollTop),
              Math.round(window.scrollY), document.elementFromPoint(x, y) === wanted];
    }
    if (event.target.id === 'sort') {
      const before = measure();
      if (document.body.dataset.variant === 'reveal') {
        wanted.scrollIntoView({block: 'center', inline: 'nearest'});
      }
      document.getElementById('geometry').textContent = JSON.stringify([before, measure()]);
    }
    if (event.target === wanted) {
      document.getElementById('hit').textContent = JSON.stringify([wanted.id, measure()]);
    }
  });
})();
