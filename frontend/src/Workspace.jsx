import { validCard } from './workspace.mjs';

function StudyCard({ card }) {
  return (
    <article
      className="demo_iframe"
      style={{ padding: '1.5rem', overflow: 'auto', overflowWrap: 'anywhere' }}
    >
      <p>{card.example}</p>
      <h3>{card.question}</h3>
      <details>
        <summary>Show the answer</summary>
        <p>{card.answer}</p>
      </details>
    </article>
  );
}

const components = new Map([
  ['study-card.v1', (card) => <StudyCard key={card.question} card={card} />],
]);

export default function Workspace({ study, goHome }) {
  const demo = study.demo;
  if (!demo)
    return (
      <div className="demo_placeholder">
        <p>Ask SIA to demonstrate a concept in chat.</p>
        <button className="start_learning_btn" onClick={goHome}>
          Go to chat
        </button>
      </div>
    );
  const card = demo.card;
  const render = validCard(card) && components.get(card.type);
  return (
    <div className="full_view">
      <div className="demo_wrapper">
        <div className="demo_header">
          <h2 className="demo_title">{demo.title}</h2>
          <p className="demo_desc">
            {demo.description} · {demo.source}
          </p>
          <button
            className="start_learning_btn"
            disabled={study.disabled}
            onClick={study.generate}
          >
            New Demo
          </button>
        </div>
        {render ? (
          render(card)
        ) : (
          <p role="alert">Unsupported lesson. Request a new demo.</p>
        )}
      </div>
    </div>
  );
}
