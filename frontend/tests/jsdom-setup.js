// jsdom has no ResizeObserver; Vue Flow needs one to exist.
globalThis.ResizeObserver ||= class {
  observe() {}
  unobserve() {}
  disconnect() {}
}
