import { render, screen } from "@testing-library/react";
import HomePage from "@/app/page";

describe("HomePage", () => {
  it("renders upload heading", () => {
    render(<HomePage />);
    expect(screen.getByText("Upload Invoices")).toBeInTheDocument();
  });
});
