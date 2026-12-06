import { useState } from 'react'
import { BookOpen, CheckCircle2, MessageSquareQuote, Scale } from 'lucide-react'
import './StoryPanel.css'

const FILTERS = [
  { id: 'all', label: 'All Context' },
  { id: 'reported_fact', label: 'Reported Facts' },
  { id: 'attributed_claim', label: 'Attributed Claims' },
  { id: 'clarification', label: 'Clarifications' },
]

function getBadgeMeta(classification) {
  switch (classification) {
    case 'reported_fact':
      return { className: 'is-fact', icon: CheckCircle2 }
    case 'attributed_claim':
      return { className: 'is-claim', icon: MessageSquareQuote }
    default:
      return { className: 'is-clarification', icon: Scale }
  }
}

export default function StoryPanel({ storyData }) {
  const [filter, setFilter] = useState('all')

  const visibleItems =
    filter === 'all'
      ? storyData.storyItems
      : storyData.storyItems.filter((item) => item.classification === filter)

  if (!storyData.storyItems || storyData.storyItems.length === 0) {
    return (
      <section className="story-panel" aria-label="Match story context">
        <div className="story-panel__header">
          <div>
            <div className="story-panel__eyebrow">
              <BookOpen size={13} />
              <span>Rivalry &amp; Narrative Context</span>
            </div>
            <h3 className="story-panel__title">{storyData.panelTitle}</h3>
            <p className="story-panel__subtitle">{storyData.panelSubtitle}</p>
          </div>
        </div>
      </section>
    )
  }

  return (
    <section className="story-panel" aria-label="The Story Behind This Fight">
      <div className="story-panel__header">
        <div>
          <div className="story-panel__eyebrow">
            <BookOpen size={13} />
            <span>Rivalry &amp; Narrative Context</span>
          </div>
          <h3 className="story-panel__title">{storyData.panelTitle}</h3>
          <p className="story-panel__subtitle">{storyData.panelSubtitle}</p>
        </div>
      </div>

      <div className="story-panel__legend" aria-label="Fact vs claim legend">
        {storyData.classificationLegend.map((entry) => {
          const badge = getBadgeMeta(entry.type)
          const Icon = badge.icon
          return (
            <div key={entry.type} className="legend-pill" title={entry.description}>
              <span className={`story-badge ${badge.className}`}>
                <Icon size={11} />
                <span>{entry.label}</span>
              </span>
            </div>
          )
        })}
      </div>

      <div className="story-panel__filters" role="tablist" aria-label="Filter story entries">
        {FILTERS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={filter === tab.id}
            className={`story-filter-btn ${filter === tab.id ? 'is-active' : ''}`}
            onClick={() => setFilter(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div className="story-panel__list">
        {visibleItems.map((item) => {
          const badge = getBadgeMeta(item.classification)
          const Icon = badge.icon
          return (
            <article key={item.id} className="story-item">
              <div className="story-item__top">
                <span className={`story-badge ${badge.className}`}>
                  <Icon size={11} />
                  <span>{item.classificationLabel}</span>
                </span>
                <span className="story-item__category">{item.category}</span>
              </div>

              <h4 className="story-item__title">{item.title}</h4>
              <p className="story-item__summary">{item.summary}</p>
              <p className="story-item__details">{item.details}</p>

              {item.speaker && (
                <div className="story-item__speaker">
                  Attributed speaker: <strong>{item.speaker}</strong>
                </div>
              )}
            </article>
          )
        })}
      </div>
    </section>
  )
}
