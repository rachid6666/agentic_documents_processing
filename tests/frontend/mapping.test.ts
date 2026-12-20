import { describe, expect, test } from "vitest";
import { sourceRectangle } from "../../apps/review/src/mapping";
import type { SourceFragment } from "../../apps/review/src/api";

const fragment: SourceFragment = {
  fragment_id: "frag_test",
  document_id: "doc_test",
  page_index: 0,
  printed_page_label: null,
  page_frame: {
    width_pt: 600,
    height_pt: 800,
    rotation_degrees: 0,
    origin: "top_left",
    unit: "pt",
    crop_origin_x_pt: 10,
    crop_origin_y_pt: 20,
    pdf_user_unit: 2,
  },
  bbox: { x0: 50, y0: 100, x1: 250, y1: 150 },
  mapping_precision: "exact",
  unresolved_reason: null,
  source_block_id: null,
  text_excerpt: null,
  original_coordinates: null,
  alignment_method: "pdf_text",
  original_text_start: null,
  original_text_end: null,
  line_start: null,
  line_end: null,
  metadata: {},
};

describe("canonical source coordinates", () => {
  test("inverts y, accounts for CropBox origin and UserUnit", () => {
    const rectangle = sourceRectangle(fragment, {
      convertToViewportRectangle: (rectangle) => rectangle,
    });
    expect(rectangle).toEqual({ left: 35, top: 345, width: 100, height: 25 });
  });
  test.each([0, 90, 180, 270])(
    "rotation %i and zoom preserve positive source geometry",
    (rotation) => {
      const result = sourceRectangle(fragment, {
        convertToViewportRectangle: (rectangle) => {
          const [x0, y0, x1, y1] = rectangle;
          const point = (x: number, y: number) =>
            rotation === 90
              ? [y * 2, -x * 2]
              : rotation === 180
                ? [-x * 2, -y * 2]
                : rotation === 270
                  ? [-y * 2, x * 2]
                  : [x * 2, y * 2];
          return [...point(x0, y0), ...point(x1, y1)];
        },
      });
      expect(result!.width).toBe(rotation % 180 ? 50 : 200);
      expect(result!.height).toBe(rotation % 180 ? 200 : 50);
    },
  );
  test.each(["unresolved", "page_only", "section_only"] as const)(
    "%s mappings never produce a highlight",
    (precision) => {
      expect(
        sourceRectangle(
          { ...fragment, mapping_precision: precision, bbox: null },
          { convertToViewportRectangle: () => [] },
        ),
      ).toBeNull();
    },
  );
});
