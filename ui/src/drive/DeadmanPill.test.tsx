import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DeadmanPill } from "./Hud";

describe("cockpit dead-man pill", () => {
  it("says motion is disabled instead of blaming the dead-man when the AGV cannot move", () => {
    const { rerender } = render(<DeadmanPill held={false} source="" active motionOff />);
    expect(screen.getByTestId("deadman")).toHaveTextContent("Motion disabled: enable motion to drive");
    rerender(<DeadmanPill held source="screen" active motionOff />);
    expect(screen.getByTestId("deadman")).toHaveTextContent("Motion disabled");
    rerender(<DeadmanPill held source="screen" active />);
    expect(screen.getByTestId("deadman")).toHaveTextContent("Dead-man held (screen)");
    rerender(<DeadmanPill held={false} source="" active={false} motionOff />);
    expect(screen.getByTestId("deadman")).toHaveTextContent("No control: take control to drive");
  });
});
