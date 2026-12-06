import { useEffect, useRef, useState } from 'react'
import {
  BookOpen,
  Bot,
  ExternalLink,
  Loader2,
  Send,
  Sparkles,
  User,
} from 'lucide-react'
import './AskClutchIQ.css'

function isHttpUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return false
  try {
    const parsed = new URL(rawUrl)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:'
  } catch {
    return false
  }
}

function getSourceBadgeClass(claimType) {
  if (claimType === 'attributed_claim' || claimType === 'attributed_proposal') {
    return 'is-attributed'
  }
  if (claimType === 'clarification') {
    return 'is-clarification'
  }
  return 'is-fact'
}

function formatFanClassification(raw) {
  const val = (raw || '').trim()
  if (!val) return ''
  const lower = val.toLowerCase()
  if (lower.includes('attributed')) return 'Player Statement / Claim'
  if (lower.includes('reported')) return 'Reported Context'
  if (lower.includes('clarification')) return 'Context Note'
  if (lower.includes('grounded')) return 'Match Context'
  return val
}

export default function AskClutchIQ({
  messages,
  isLoading,
  suggestedQuestions,
  onAskQuestion,
}) {
  const [input, setInput] = useState('')
  const threadContainerRef = useRef(null)
  const prevMessageCountRef = useRef(messages.length)

  useEffect(() => {
    const grew = messages.length > prevMessageCountRef.current
    prevMessageCountRef.current = messages.length
    if (!grew && !isLoading) return

    const el = threadContainerRef.current
    if (el && el.scrollHeight > el.clientHeight) {
      el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
    }
  }, [messages.length, isLoading])

  const handleSubmit = (e) => {
    e.preventDefault()
    if (!input.trim() || isLoading) return
    onAskQuestion(input)
    setInput('')
  }

  const questions = Array.isArray(suggestedQuestions) ? suggestedQuestions : []

  return (
    <section className="ask-card" aria-label="Ask RivalIQ Q&A">
      <div className="ask-card__header">
        <div>
          <div className="ask-card__eyebrow">
            <Sparkles size={13} />
            <span>Rivalry Q&amp;A</span>
          </div>
          <h3 className="ask-card__title">Ask About This Matchup</h3>
        </div>
      </div>

      {questions.length > 0 && (
        <div className="ask-card__prompts">
          <div className="ask-card__prompts-label">Quick Questions</div>
          <div className="ask-card__chips">
            {questions.map((q) => (
              <button
                key={q}
                type="button"
                className="ask-chip"
                disabled={isLoading}
                onClick={() => onAskQuestion(q)}
              >
                {q}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="ask-card__thread" ref={threadContainerRef} role="log" aria-live="polite">
        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`chat-msg ${msg.role === 'user' ? 'chat-msg--user' : 'chat-msg--assistant'}`}
          >
            <div className="chat-msg__avatar" aria-hidden="true">
              {msg.role === 'user' ? <User size={14} /> : <Bot size={14} />}
            </div>
            <div className="chat-msg__bubble">
              {msg.role === 'assistant' && (
                <div className="chat-msg__meta">
                  <span className="chat-msg__source">RivalIQ</span>
                  {msg.classification && (
                    <span className="chat-msg__class">
                      {formatFanClassification(msg.classification)}
                    </span>
                  )}
                </div>
              )}

              {msg.sections && msg.sections.length > 0 ? (
                <div className="chat-msg__sections">
                  {msg.sections.map((sec) => (
                    <div key={sec.key || sec.heading} className="chat-section">
                      <div className="chat-section__heading">{sec.heading}</div>
                      <p className="chat-section__body">{sec.content}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="chat-msg__text">{msg.text}</p>
              )}

              {msg.role === 'assistant' && msg.sources && msg.sources.length > 0 && (
                <div className="chat-msg__sources">
                  <div className="chat-msg__sources-label">
                    <BookOpen size={11} />
                    <span>Sources</span>
                  </div>
                  <ul className="chat-msg__source-list">
                    {msg.sources.map((src, idx) => {
                      const isObj = typeof src === 'object' && src !== null
                      const title = isObj ? src.title : String(src)
                      const origin = isObj ? src.origin : ''
                      const statusLabel = isObj ? src.status_label : ''
                      const claimType = isObj ? src.claim_type : 'reported_fact'
                      const validUrl = isObj && isHttpUrl(src.url) ? src.url : null
                      return (
                        <li key={isObj ? src.story_id || idx : idx} className="chat-source-item">
                          <div className="chat-source-item__top">
                            {validUrl ? (
                              <a
                                href={validUrl}
                                target="_blank"
                                rel="noreferrer"
                                className="chat-source-item__title backstory-source-link"
                              >
                                <span>{title}</span>
                                <ExternalLink size={11} />
                              </a>
                            ) : (
                              <span className="chat-source-item__title">{title}</span>
                            )}
                            {statusLabel && (
                              <span
                                className={`chat-source-item__badge ${getSourceBadgeClass(
                                  claimType
                                )}`}
                              >
                                {statusLabel}
                              </span>
                            )}
                          </div>
                          {origin && (
                            <span className="chat-source-item__origin">{origin}</span>
                          )}
                        </li>
                      )
                    })}
                  </ul>
                </div>
              )}
            </div>
          </div>
        ))}

        {isLoading && (
          <div className="chat-msg chat-msg--assistant chat-msg--loading">
            <div className="chat-msg__avatar" aria-hidden="true">
              <Loader2 size={14} className="spin-icon" />
            </div>
            <div className="chat-msg__bubble">
              <div className="chat-loading-row">
                <span>Checking verified rivalry history...</span>
              </div>
            </div>
          </div>
        )}
      </div>

      <form className="ask-card__form" onSubmit={handleSubmit}>
        <input
          type="text"
          className="ask-card__input"
          placeholder="Ask a question about this rivalry..."
          value={input}
          disabled={isLoading}
          onChange={(e) => setInput(e.target.value)}
          aria-label="Ask RivalIQ a question"
        />
        <button
          type="submit"
          className="ask-card__send"
          disabled={!input.trim() || isLoading}
          aria-label="Send question"
        >
          {isLoading ? <Loader2 size={15} className="spin-icon" /> : <Send size={15} />}
        </button>
      </form>
    </section>
  )
}
