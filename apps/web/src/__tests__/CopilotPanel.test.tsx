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

  it('renders "Ask the Analyst" header', () => {
    render(<CopilotPanel {...defaultProps} />)
    expect(screen.getByText('Ask the Analyst')).toBeInTheDocument()
  })

  it('renders input area for messages', () => {
    const { container } = render(<CopilotPanel {...defaultProps} />)
    const textarea = container.querySelector('textarea')
    expect(textarea).not.toBeNull()
  })

  it('shows empty state prompt when no messages', () => {
    render(<CopilotPanel {...defaultProps} />)
    expect(screen.getByText(/Ask the Analyst anything about your portfolio/i)).toBeInTheDocument()
  })

  it('renders close button', () => {
    render(<CopilotPanel {...defaultProps} />)
    const closeBtn = screen.getByLabelText('Close')
    expect(closeBtn).toBeInTheDocument()
    fireEvent.click(closeBtn)
    expect(defaultProps.onClose).toHaveBeenCalled()
  })

  it('renders new chat button', () => {
    render(<CopilotPanel {...defaultProps} />)
    const newChatBtn = screen.getByLabelText('New chat')
    expect(newChatBtn).toBeInTheDocument()
  })
})
