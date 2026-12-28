import React from "react";
import mascot from "./public/onlybots.svg?raw";

export default function Logo() {
  return (
    <span
      className="siteLogo"
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: mascot }}
    />
  );
}
