import React, { useEffect, useRef } from "react";
import artwork from "./crowd.svg?raw";

export default function Crowd() {
  const layer = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const root = layer.current!;
    const svg = new DOMParser().parseFromString(
      artwork,
      "image/svg+xml",
    ).documentElement;
    const robots = Array.from(svg.querySelectorAll("g"))
      .map((node) => {
        const [, x, y] = node
          .getAttribute("transform")!
          .match(/translate\((-?\d+) (-?\d+)\)/)!;
        return { node, x: Number(x), y: Number(y) };
      })
      .filter((r) => r.x >= 0 && r.x < 540 && r.y >= 0 && r.y < 420);
    let active = "";
    function clear() {
      active = "";
      root.replaceChildren();
    }
    function hover(e: PointerEvent) {
      if (
        e.pointerType === "touch" ||
        (e.target as Element).closest("header,.intro,dialog")
      )
        return clear();
      const scale = matchMedia("(max-width:760px)").matches ? 390 / 540 : 1;
      const bounds = root.getBoundingClientRect();
      if (
        e.clientY < bounds.top ||
        e.clientY > bounds.bottom ||
        e.clientX < bounds.left ||
        e.clientX > bounds.right
      )
        return clear();
      const pointerX = e.clientX - bounds.left;
      const pointerY = e.clientY - bounds.top;
      const origin = (bounds.width - 540 * scale) / 2;
      let nearest = 48 * scale;
      let selected = null;
      for (const r of robots) {
        const x = origin + r.x * scale;
        const y = r.y * scale;
        const left =
          x + Math.round((pointerX - x) / (540 * scale)) * 540 * scale;
        const top =
          y + Math.round((pointerY - y) / (420 * scale)) * 420 * scale;
        const distance = Math.hypot(left - pointerX, top - pointerY);
        if (distance < nearest) {
          selected = { r, left, top };
          nearest = distance;
        }
      }
      if (!selected) return clear();
      const { r, left, top } = selected;
      const key = left + "," + top;
      if (active === key) return;
      active = key;
      const sprite = document.importNode(svg, false);
      sprite.setAttribute("viewBox", "-50 -65 100 150");
      sprite.setAttribute("width", String(100 * scale));
      sprite.setAttribute("height", String(150 * scale));
      sprite.style.left = left - 50 * scale + "px";
      sprite.style.top = top - 65 * scale + "px";
      const character = document.importNode(r.node, true);
      character.setAttribute(
        "transform",
        character.getAttribute("transform")!.replace(/translate\([^)]+\)/, ""),
      );
      sprite.append(character);
      root.replaceChildren(sprite);
    }
    window.addEventListener("resize", clear);
    window.addEventListener("scroll", clear);
    window.addEventListener("pointermove", hover);
    document.addEventListener("pointerleave", clear);
    return () => {
      window.removeEventListener("resize", clear);
      window.removeEventListener("scroll", clear);
      window.removeEventListener("pointermove", hover);
      document.removeEventListener("pointerleave", clear);
    };
  }, []);
  return <div className="crowd" aria-hidden="true" ref={layer} />;
}
