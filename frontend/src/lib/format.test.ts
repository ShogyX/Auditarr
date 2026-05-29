import { describe, expect, it } from "vitest";

import {
  fmtBytes,
  fmtDur,
  fmtNum,
  fmtTB,
  formatBuildLabel,
  sevToClass,
} from "@/lib/format";

describe("format helpers", () => {
  it("fmtNum handles null/undefined", () => {
    expect(fmtNum(null)).toBe("0");
    expect(fmtNum(undefined)).toBe("0");
    expect(fmtNum(1234)).toBe("1,234");
  });

  it("fmtBytes scales up the units", () => {
    expect(fmtBytes(0)).toBe("0 B");
    expect(fmtBytes(1024)).toBe("1.0 KB");
    expect(fmtBytes(1024 * 1024 * 1024)).toBe("1.0 GB");
    expect(fmtBytes(null)).toBe("—");
  });

  it("fmtTB formats with one decimal", () => {
    expect(fmtTB(47.2)).toBe("47.2 TB");
  });

  it("fmtDur picks the right unit", () => {
    expect(fmtDur(45)).toBe("45s");
    expect(fmtDur(125)).toBe("2m 5s");
    expect(fmtDur(3700)).toBe("1h 1m");
    expect(fmtDur(null)).toBe("—");
  });

  it("sevToClass maps known severities", () => {
    expect(sevToClass.ok).toBe("sev-ok");
    expect(sevToClass.unplayable).toBe("sev-error");
    expect(sevToClass.possible_malicious).toBe("sev-crit");
  });

  describe("formatBuildLabel", () => {
    it("shows short sha + date when the build is commit-stamped", () => {
      const out = formatBuildLabel({
        appVersion: "1.9.0",
        commitSha: "5b06307172737d5c05573437dee2a3e799950688",
        commitDate: "2026-05-29T08:17:31+00:00",
      });
      expect(out.label).toBe("5b06307 · 2026-05-29");
      expect(out.title).toContain("5b06307172737d5c05573437dee2a3e799950688");
      expect(out.title).toContain("v1.9.0");
    });

    it("shows just the short sha when no commit date", () => {
      expect(formatBuildLabel({ commitSha: "abcdef1234" }).label).toBe(
        "abcdef1",
      );
    });

    it("falls back to the version string when sha is unknown/empty", () => {
      expect(
        formatBuildLabel({ appVersion: "1.9.0-updater-e2e", commitSha: "unknown" })
          .label,
      ).toBe("v1.9.0-updater-e2e");
      expect(
        formatBuildLabel({ appVersion: "v2.0.0", commitSha: "" }).label,
      ).toBe("v2.0.0");
    });

    it("returns an em-dash while the version probe is loading", () => {
      expect(formatBuildLabel({}).label).toBe("—");
    });

    it("ignores an unparseable commit date", () => {
      const out = formatBuildLabel({ commitSha: "deadbeef", commitDate: "nope" });
      expect(out.label).toBe("deadbee");
    });
  });
});
