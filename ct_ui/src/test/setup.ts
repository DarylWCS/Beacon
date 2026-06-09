import '@testing-library/jest-dom/vitest';
import { vi } from 'vitest';

// jsdom has no ResizeObserver; chart components instantiate one in an effect.
vi.stubGlobal(
  'ResizeObserver',
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);
