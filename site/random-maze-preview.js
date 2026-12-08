(() => {
  const examples = window.neuroflyMazeExamples;
  const byId = id => document.getElementById(id);
  const canvas = byId('maze-preview-board');
  const context = canvas?.getContext('2d');
  const next = byId('maze-preview-next');
  if (!context || !next || !Array.isArray(examples) || examples.length < 2) return;
  let index = 0;
  const keys = ['old-left', 'old-right', 'new-left', 'new-right'];
  const directions = {UP: [0, -1], RIGHT: [1, 0], DOWN: [0, 1], LEFT: [-1, 0]};
  function render() {
    const {grid, fly, enemies, odor} = examples[index];
    const cell = 30;
    const dot = (x, y, r, color) => {
      context.fillStyle = color;
      context.beginPath();
      context.arc(x * cell + cell / 2, y * cell + cell / 2, r, 0, Math.PI * 2);
      context.fill();
    };
    context.fillStyle = '#061712';
    context.fillRect(0, 0, canvas.width, canvas.height);
    grid.forEach((row, y) => Array.from(row).forEach((item, x) => {
      if (item === '#') {
        context.fillStyle = '#2a5146';
        context.fillRect(x * cell + 1, y * cell + 1, cell - 2, cell - 2);
      } else if (item === '.') dot(x, y, 2.7, '#b1cbaa');
      else if (item === 'o') dot(x, y, 6, '#f8ce68');
    }));
    enemies.forEach(e => dot(e.x,e.y,10,'#ff787f'));
    dot(fly.x,fly.y,10,'#c7fb85');
    const [dx, dy] = directions[fly.dir] || [1, 0];
    context.strokeStyle = '#102c20';
    context.lineWidth = 3;
    context.beginPath();
    context.moveTo((fly.x + .5) * cell, (fly.y + .5) * cell);
    context.lineTo((fly.x + .5) * cell + dx * 8, (fly.y + .5) * cell + dy * 8);
    context.stroke();
    byId('maze-preview-round').textContent = `樣本 ${index + 1} / ${examples.length} · 19 × 14 格`;
    odor.flat().forEach((value, i) => {
      byId('maze-odor-' + keys[i]).textContent = value.toFixed(1) + '%';
    });
  }
  next.addEventListener('click', () => { index = (index + 1) % examples.length; render(); });
  next.disabled = false;
  render();
})();
