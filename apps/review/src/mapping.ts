import type { SourceFragment } from "./api";

export interface PDFViewport {
  convertToViewportRectangle(rectangle: number[]): number[];
}

export function sourceRectangle(
  fragment: SourceFragment,
  viewport: PDFViewport,
) {
  if (
    !fragment.bbox ||
    !["exact", "approximate"].includes(fragment.mapping_precision)
  )
    return null;
  const box = fragment.bbox;
  const frame = fragment.page_frame;
  const unit = frame.pdf_user_unit;
  const rectangle = [
    frame.crop_origin_x_pt + box.x0 / unit,
    frame.crop_origin_y_pt + (frame.height_pt - box.y1) / unit,
    frame.crop_origin_x_pt + box.x1 / unit,
    frame.crop_origin_y_pt + (frame.height_pt - box.y0) / unit,
  ];
  const transformed = viewport.convertToViewportRectangle(rectangle);
  return {
    left: Math.min(transformed[0], transformed[2]),
    top: Math.min(transformed[1], transformed[3]),
    width: Math.abs(transformed[2] - transformed[0]),
    height: Math.abs(transformed[3] - transformed[1]),
  };
}
