// Reject login pages and truncated responses before the browser starts a download.
export async function hasPdfEnvelope(file: Blob) {
  if (file.type.split(";")[0] !== "application/pdf") return false
  const header = await file.slice(0, 5).text()
  const trailer = await file.slice(-1024).text()
  return header === "%PDF-" && trailer.trimEnd().endsWith("%%EOF")
}
