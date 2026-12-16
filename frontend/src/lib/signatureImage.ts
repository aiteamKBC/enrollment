/** Largest uploaded image kept, in CSS pixels; and the server's size limit. */
const UPLOAD_MAX_W = 480;
const UPLOAD_MAX_H = 160;
const MAX_SIGNATURE_CHARS = 380_000;

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error('That image could not be read.'));
    img.src = src;
  });
}

/** An uploaded PNG/JPEG, fitted and flattened onto white, as a PNG data URL. */
export async function imageFileToSignature(file: File): Promise<string> {
  if (!/^image\/(png|jpeg)$/.test(file.type)) throw new Error('Please upload a PNG or JPEG image of your signature.');
  if (file.size > 5 * 1024 * 1024) throw new Error('That image is over 5 MB. Please use a smaller one.');
  const src = window.URL.createObjectURL(file);
  try {
    const img = await loadImage(src);
    let scale = Math.min(1, UPLOAD_MAX_W / img.width, UPLOAD_MAX_H / img.height);
    for (let attempt = 0; attempt < 4; attempt++) {
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.round(img.width * scale));
      canvas.height = Math.max(1, Math.round(img.height * scale));
      const context = canvas.getContext('2d');
      if (!context) throw new Error('Signature upload is not available in this browser.');
      context.fillStyle = '#ffffff';
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(img, 0, 0, canvas.width, canvas.height);
      const dataUrl = canvas.toDataURL('image/png');
      if (dataUrl.length <= MAX_SIGNATURE_CHARS) return dataUrl;
      scale *= 0.7;
    }
    throw new Error('That image is too detailed to use as a signature. Please try a simpler one.');
  } finally {
    window.URL.revokeObjectURL(src);
  }
}

