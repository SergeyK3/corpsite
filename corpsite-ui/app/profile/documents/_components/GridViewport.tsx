"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import styles from "./GridViewport.module.css";

export default function GridViewport({ children, language }: {
  children: ReactNode;
  language: "ru" | "kk";
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const top = useRef<HTMLDivElement>(null);
  const dragOffset = useRef<number | null>(null);
  const id = useId();
  const [dimensions, setDimensions] = useState({ content: 0, view: 0 });
  const [scrollLeft, setScrollLeft] = useState(0);
  const horizontalLabel = language === "ru" ? "Горизонтальная прокрутка таблицы" : "Кестені көлденең айналдыру";
  const maxScroll = Math.max(0, dimensions.content - dimensions.view);
  const thumbWidth = maxScroll ? Math.min(dimensions.view, Math.max(48,
    dimensions.view * dimensions.view / dimensions.content)) : dimensions.view;
  const thumbTravel = Math.max(0, dimensions.view - thumbWidth);
  const thumbLeft = maxScroll ? Math.min(thumbTravel, scrollLeft / maxScroll * thumbTravel) : 0;
  const scrollTo = (left: number) => {
    const body = viewport.current;
    if (!body) return;
    const next = Math.min(maxScroll, Math.max(0, left));
    body.scrollLeft = next;
    setScrollLeft(body.scrollLeft);
  };
  const pointerLeft = (clientX: number) => {
    const bar = top.current;
    if (!bar || !thumbTravel || dragOffset.current === null) return;
    const x = clientX - bar.getBoundingClientRect().left - dragOffset.current;
    scrollTo(x / thumbTravel * maxScroll);
  };

  useEffect(() => {
    const body = viewport.current;
    if (!body) return;
    const measure = () => {
      const table = body.firstElementChild as HTMLElement | null;
      const view = body.clientWidth;
      const fullWidth = Math.max(body.scrollWidth, table?.scrollWidth ?? 0,
        table?.getBoundingClientRect().width ?? 0);
      const content = fullWidth > view + 1 ? fullWidth : 0;
      setDimensions((previous) => previous.content === content && previous.view === view ? previous : { content, view });
      setScrollLeft(body.scrollLeft);
    };
    const observer = new ResizeObserver(measure);
    observer.observe(body);
    const table = body.firstElementChild;
    if (table) observer.observe(table);
    window.addEventListener("resize", measure);
    measure();
    return () => { observer.disconnect(); window.removeEventListener("resize", measure); };
  }, []);

  return <div className="max-w-full min-w-0 rounded-lg border border-zinc-200 dark:border-zinc-700">
    <div ref={top} tabIndex={maxScroll ? 0 : -1} role="scrollbar" aria-orientation="horizontal"
      aria-label={horizontalLabel} aria-controls={id} aria-valuemin={0} aria-valuemax={Math.round(maxScroll)}
      aria-valuenow={Math.round(scrollLeft)} data-testid="grid-top-scroll" className={styles.topScroll}
      onPointerDown={(event) => {
        if (!maxScroll) return;
        const x = event.clientX - event.currentTarget.getBoundingClientRect().left;
        dragOffset.current = x >= thumbLeft && x <= thumbLeft + thumbWidth ? x - thumbLeft : thumbWidth / 2;
        event.currentTarget.setPointerCapture(event.pointerId);
        pointerLeft(event.clientX);
      }}
      onPointerMove={(event) => { if (dragOffset.current !== null) pointerLeft(event.clientX); }}
      onPointerUp={(event) => {
        dragOffset.current = null;
        if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
      }}
      onKeyDown={(event) => {
        const step = event.key === "PageUp" || event.key === "PageDown" ? dimensions.view * 0.8 : 80;
        const next = event.key === "Home" ? 0 : event.key === "End" ? maxScroll :
          event.key === "ArrowLeft" || event.key === "PageUp" ? scrollLeft - step :
          event.key === "ArrowRight" || event.key === "PageDown" ? scrollLeft + step : null;
        if (next !== null) { event.preventDefault(); scrollTo(next); }
      }}>
      <div className={styles.topThumb} style={{ width: thumbWidth, left: thumbLeft }} aria-hidden="true" />
    </div>
    <div ref={viewport} id={id} data-testid="grid-viewport" className={styles.viewport}
      onScroll={(event) => setScrollLeft(event.currentTarget.scrollLeft)}>
      {children}
    </div>
  </div>;
}
