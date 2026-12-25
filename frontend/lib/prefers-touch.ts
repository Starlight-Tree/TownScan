/** 主な入力が指の端末か（CSS の pointer: coarse）。matchMedia が無い環境では false */
export function prefersTouch(): boolean {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches;
}
