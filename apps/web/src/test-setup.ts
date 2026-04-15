import '@testing-library/jest-dom'

// jsdom doesn't implement scrollIntoView — stub it globally for all tests
Element.prototype.scrollIntoView = () => {}
