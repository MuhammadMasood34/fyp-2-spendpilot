/** The same limit the API uses. */
export const MAX_BYTES = 10 * 1024 * 1024;

export const HEIC_MESSAGE =
  "This photo is in HEIC format, which can't be read here. Use a JPEG, PNG, WebP or PDF.";

const READABLE = "application/pdf,image/jpeg,image/png,image/webp";

/**
 * What the file picker offers. A phone converts its HEIC photos by itself when a page asks for
 * JPEG, so HEIC is left out there. On a computer it is offered, because we may be able to convert it.
 */
export const accepted = (phone: boolean) => (phone ? READABLE : `${READABLE},.heic,.heif`);

/** iPhones save photos like this. The type is often missing, so the first bytes decide. */
export async function isHeic(file: Blob): Promise<boolean> {
  const start = new TextDecoder("latin1").decode(await file.slice(4, 12).arrayBuffer());
  return /^ftyp(hei[cxms]|hev[cx]|mif1|msf1|avif)/.test(start);
}

/** Safari can open HEIC and Chrome cannot. Where it opens, save it again as a JPEG. */
export async function toJpeg(file: File): Promise<File> {
  const url = URL.createObjectURL(file);
  try {
    const photo = new Image();
    photo.src = url;
    await photo.decode();
    // Phones refuse very large canvases, and the reader never needs more than this.
    const scale = Math.min(1, 3000 / Math.max(photo.naturalWidth, photo.naturalHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(photo.naturalWidth * scale);
    canvas.height = Math.round(photo.naturalHeight * scale);
    canvas.getContext("2d")!.drawImage(photo, 0, 0, canvas.width, canvas.height);
    const jpeg = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.92));
    if (!jpeg || jpeg.type !== "image/jpeg") throw new Error("not converted");
    return new File([jpeg], file.name.replace(/\.hei[cf]$/i, "") + ".jpg", { type: "image/jpeg" });
  } finally {
    URL.revokeObjectURL(url);
  }
}
