import { PDFDocument } from "pdf-lib";

export interface SearchableOverlayPage {
  overlayPageIndex: number;
  targetPageIndex: number;
}

export async function mergeSearchableOverlay(
  baseBytes: Uint8Array,
  overlayBytes: Uint8Array,
  pages: SearchableOverlayPage[]
): Promise<Uint8Array> {
  const baseDocument = await PDFDocument.load(baseBytes, {
    updateMetadata: false,
  });
  const embeddedPages = await baseDocument.embedPdf(
    overlayBytes,
    pages.map((page) => page.overlayPageIndex)
  );

  for (const [index, mapping] of pages.entries()) {
    const targetPage = baseDocument.getPage(mapping.targetPageIndex);
    const overlayPage = embeddedPages[index];
    if (!overlayPage) {
      throw new Error(`Missing searchable overlay page ${index + 1}`);
    }
    const { height, width } = targetPage.getSize();
    targetPage.drawPage(overlayPage, { height, width, x: 0, y: 0 });
  }

  return baseDocument.save({
    addDefaultPage: false,
    updateFieldAppearances: false,
    useObjectStreams: false,
  });
}
