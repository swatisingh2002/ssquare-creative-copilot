import { describe, expect, it } from "vitest";
import { clientIp } from "@/lib/client-ip";

describe("clientIp", () => {
  it("takes the entry appended by the trusted proxy, not the forgeable leftmost one", () => {
    expect(clientIp("6.6.6.6, 203.0.113.7", 1)).toBe("203.0.113.7");
    expect(clientIp("6.6.6.6, 203.0.113.7, 10.0.0.2", 2)).toBe("203.0.113.7");
  });
  it("returns null without trusted hops or with too few entries", () => {
    expect(clientIp("203.0.113.7", 0)).toBeNull();
    expect(clientIp(null, 1)).toBeNull();
    expect(clientIp("203.0.113.7", 2)).toBeNull();
  });
});
