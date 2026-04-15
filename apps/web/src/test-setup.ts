import '@testing-library/jest-dom'

// jsdom doesn't implement scrollIntoView — stub it globally for all tests
Element.prototype.scrollIntoView = () => {}

// jsdom doesn't implement IntersectionObserver — stub for lazy-load tests
class MockIntersectionObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
  takeRecords(): IntersectionObserverEntry[] { return [] }
  readonly root = null
  readonly rootMargin = ''
  readonly thresholds = []
}
;(globalThis as any).IntersectionObserver = MockIntersectionObserver

// jsdom doesn't implement ResizeObserver — stub for Recharts and other layout libs
class MockResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
;(globalThis as any).ResizeObserver = MockResizeObserver
