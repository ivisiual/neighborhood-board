function canvasFor(page) {
  return new Promise((resolve, reject) => {
    wx.createSelectorQuery().in(page).select('#photoCanvas').fields({ node: true }).exec(rows => {
      const canvas = rows?.[0]?.node;
      if (canvas) resolve(canvas);
      else reject(new Error('图片处理组件未就绪，请稍后重试'));
    });
  });
}
async function preparePhoto(canvas, path) {
  const img = canvas.createImage();
  await new Promise((resolve, reject) => {
    img.onload = resolve;
    img.onerror = () => reject(new Error('这张图片无法读取，请移除后重新选择'));
    img.src = path;
  });
  const fs = wx.getFileSystemManager();
  async function render(edge, quality) {
    const scale = Math.min(1, edge / Math.max(img.width, img.height));
    canvas.width = Math.max(1, Math.round(img.width * scale));
    canvas.height = Math.max(1, Math.round(img.height * scale));
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    const filePath = await new Promise((resolve, reject) => wx.canvasToTempFilePath({
      canvas, width: canvas.width, height: canvas.height, destWidth: canvas.width, destHeight: canvas.height,
      fileType: 'jpg', quality, success: r => resolve(r.tempFilePath),
      fail: () => reject(new Error('这张图片暂时无法处理，请重新选择'))
    }));
    try {
      return await new Promise((resolve, reject) => fs.readFile({ filePath, encoding: 'base64',
        success: r => resolve(r.data), fail: () => reject(new Error('图片读取失败，请重试')) }));
    } finally { fs.unlink({ filePath, fail: () => {} }); }
  }
  let image = await render(1440, 0.8);
  if (image.length > 524288) image = await render(960, 0.68);
  if (image.length > 524288) image = await render(720, 0.6);
  let thumb = await render(156, 0.65);
  if (thumb.length > 21848) thumb = await render(100, 0.5);
  return { image, thumb };
}
module.exports = { canvasFor, preparePhoto };
