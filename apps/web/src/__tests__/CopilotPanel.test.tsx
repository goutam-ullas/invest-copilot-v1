import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { CopilotPanel } from '@/components/chat/CopilotPanel'

// Mock ChatProvider
const mockSendMessage = vi.fn()
const mockAddLocalMessage = vi.fn()
const mockNewSession = vi.fn()
const mockSwitchSession = vi.fn()
const mockDeleteSession = vi.fn()
const mockSetArtifact = vi.fn()
const mockStopStreaming = vi.fn()
const mockRetryLastMessage = vi.fn()

vi.mock('@/providers/ChatProvider', () => ({
  useChat: () => ({
    messages: [],
    streaming: false,
    thinking: false,
    thinkingSlow: false,
    thinkingText: '',
    streamError: null,
    sendMessage: mockSendMessage,
    addLocalMessage: mockAddLocalMessage,
    stopStreaming: mockStopStreaming,
    retryLastMessage: mockRetryLastMessage,
    setArtifact: mockSetArtifact,
    sessions: [],
    currentSessionId: 'sess-1',
    newSession: mockNewSession,
    switchSession: mockSwitchSession,
    deleteSession: mockDeleteSession,
  }),
}))

// Mock AuthProvider
vi.mock('@/providers/AuthProvider', () => ({
  useAuth: () => ({
    planTier: 'pro',
    isDemoSession: false,
  }),
}))

// Mock API client functions
vi.mock('@/lib/client', () => ({
  portfolioImportCsv: vi.fn(),
  portfolioExtractScreenshot: vi.fn(),
  clearApiCache: vi.fn(),
  getAdvisorUsage: vi.fn().mockResolvedValue(null),
  portfolioEnrichedHoldings: vi.fn().mockResolvedValue({ holdings: [] }),
}))

// Mock PostHog
vi.mock('@/providers/PostHogProvider', () => ({
  trackEvent: vi.fn(),
}))

// Mock chatParser
vi.mock('@/lib/chatParser', () => ({
  parseMessageContent: (content: string) => <span>{content}</span>,
}))

// Mock OnboardingChecklist
vi.mock('@/components/onboarding/OnboardingChecklist', () => ({
  OnboardingChecklist: () => null,
}))

// Mock ScreenerResultsTable
vi.mock('@/components/chat/ScreenerResultsTable', () => ({
  ScreenerResultsTable: () => <div>Screener Table</div>,
}))

describe('CopilotPanel', () => {
  const defaultProps = {
    screen: 'portfolio' as const,
    onOpenResearch: vi.fn(),
    onNavigate: vi.fn(),
    onClose: vi.fn(),
  }

  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('renders the portfolio empty state', () => {
    render(<CopilotPanel {...defaultProps} />)
    expect(screen.getAllByText('Upload your portfolio').length).toBeGreaterThan(0)
  })

  it('renders input area for messages', () => {
    const { container } = render(<CopilotPanel {...defaultProps} />)
    const textarea = container.querySelector('textarea')
    expect(textarea).not.toBeNull()
  })

  it('shows empty state prompt when no messages', () => {
    render(<CopilotPanel {...defaultProps} />)
    expect(screen.getByText('Try a sample portfolio')).toBeInTheDocument()
    expect(screen.getByText('Research a stock')).toBeInTheDocument()
  })

  it('sends a prompt from an empty-state card', () => {
    render(<CopilotPanel {...defaultProps} />)
    fireEvent.click(screen.getByText('Research a stock'))
    expect(mockSendMessage).toHaveBeenCalledWith(
      'Give me a deep dive on NVDA. Is the valuation justified?',
      expect.objectContaining({ screen: 'portfolio' }),
    )
  })

  it('keeps conversation controls out of the panel chrome', () => {
    render(<CopilotPanel {...defaultProps} />)
    expect(screen.queryByLabelText('New chat')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Close')).not.toBeInTheDocument()
  })
})
