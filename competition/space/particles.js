// A stable stippled landscape, redrawn only when the stage changes size.
function drawParticles(canvas, sparks) {
  const width = canvas.clientWidth, height = canvas.clientHeight;
  const scale = Math.min(devicePixelRatio, 2);
  canvas.width = width * scale;
  canvas.height = height * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  let seed = 7521;
  function random() {
    seed = seed * 16807 % 2147483647;
    return seed / 2147483647;
  }
  function dot(x, y, alpha, size) {
    ctx.globalAlpha = alpha;
    ctx.fillRect(x, y, size, size);
  }
  ctx.fillStyle = "#f4ede3";
  for (let i = 0; i < width * height / 375; i++) {
    dot(random() * width, random() * height, random() ** 3 * .55, .4 + random() ** 4 * 1.4);
  }
  for (let i = 0; i < width * 38; i++) {
    const t = random(), x = t * width;
    const spread = random() ** 2 * (random() - .5);
    const y = .79 - .12 * Math.cos(5.3 * t + .7) + .026 * Math.sin(14 * t + spread * 4);
    const fade = Math.abs(t - .59);
    dot(x, (y + spread * .3) * height, (.05 + random() ** 4) * fade * .88, .42 + random() * 1.1);
  }
  const w = sparks.clientWidth, h = sparks.clientHeight;
  sparks.width = w * scale;
  sparks.height = h * scale;
  const glow = sparks.getContext("2d");
  glow.scale(scale, scale);
  glow.fillStyle = "#ff905a";
  for (let i = 0; i < w * 4; i++) {
    const t = random();
    const y = .5 + (random() - .5) * (.05 + t * .84) + Math.sin(t * 9) * .065;
    glow.globalAlpha = random() ** 2 * .7;
    const size = .5 + random() * 1.3;
    glow.fillRect(t * w, y * h, size, size);
  }
}
const particleLayout = new ResizeObserver(() => drawParticles($("#dust"), $("#sparks")));
particleLayout.observe(stage);
particleLayout.observe($("#sparks"));
