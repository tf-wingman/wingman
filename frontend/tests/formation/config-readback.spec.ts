import { expect, test } from "@playwright/test";
import {
  confirmReadback,
  type Config,
} from "../../packages/ui/src/config-state";

const target = { service: "hangar", id: "node" };
function view(effective: unknown, pending: unknown = null): Config {
  return {
    target,
    revision: 2,
    observed_at: "2026-12-07T00:00:00Z",
    drift: null,
    settings: [
      {
        key: "handles",
        label: "Handles",
        type: "object",
        mutable: true,
        restart_required: true,
        effective,
        pending,
      },
    ],
  };
}
test("structured Config readback ignores object key order but preserves array order and value types", () => {
  const command = {
    target,
    acceptedRevision: 2,
    changes: { handles: { a: 1, b: ["x", "y"] } },
  };
  expect(confirmReadback(command, view({ b: ["x", "y"], a: 1 }))).toContain(
    "applied and read back",
  );
  expect(() =>
    confirmReadback(command, view({ a: "1", b: ["x", "y"] })),
  ).toThrow("saved values could not be confirmed");
  expect(() => confirmReadback(command, view({ a: 1, b: ["y", "x"] }))).toThrow(
    "saved values could not be confirmed",
  );
});
test("readback distinguishes saved restart values from currently effective values", () => {
  const command = {
    target,
    acceptedRevision: 2,
    changes: { handles: { discord: "commander" } },
  };
  expect(
    confirmReadback(command, view({}, { discord: "commander" })),
  ).toContain("await restart");
  expect(() => confirmReadback(command, view({}))).toThrow(
    "saved values could not be confirmed",
  );
});
