export default function Roadmap({ study }) {
  const { sessionState, roadmap } = study;
  const milestones = roadmap?.milestones || [];
  const handleAdvance = () => study.move('/roadmap/advance');
  const phaseColour = {
    Foundational: '#9e0000',
    Intermediate: '#b35c00',
    Advanced: '#1a5c1a',
  };
  return (
    <div className="roadmap_container">
      <h1 className="roadmap_box">ROADMAP</h1>

      {milestones.length === 0 ? (
        <p className="roadmap_empty">
          Tell SIA your learning goal in the chat to generate your roadmap.
        </p>
      ) : (
        <div className="roadmap_list">
          {milestones.map((m) => (
            <div
              key={m.id}
              className={`milestone_item ${m.is_active ? 'milestone_active' : ''} ${m.completed ? 'milestone_done' : ''}`}
            >
              <span
                className="milestone_phase_dot"
                style={{ background: phaseColour[m.phase] || '#444' }}
              />
              <span className="milestone_title">{m.title}</span>
              {m.completed && <span className="milestone_check">✓</span>}
              {(m.concepts || []).length > 0 && (
                <div className="concept_list">
                  {m.concepts.map((c) => {
                    const pct = Math.round((c.mastery || 0) * 100);
                    return (
                      <div key={c.id} className="concept_row">
                        <span className="concept_name">{c.name}</span>
                        <span className="concept_bar">
                          <span
                            className="concept_bar_fill"
                            style={{ width: `${pct}%` }}
                          />
                        </span>
                        <span className="concept_score">{pct}%</span>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          ))}

          {sessionState.day_completed && (
            <button
              className="advance_btn"
              disabled={study.disabled}
              onClick={handleAdvance}
            >
              Next Milestone →
            </button>
          )}

          {roadmap?.teaching && (
            <div className="teaching_box">
              <p className="teaching_title">HOW SIA IS TEACHING YOU</p>
              <p className="teaching_now">
                {roadmap.teaching.chosen.approach_name} · depth{' '}
                {roadmap.teaching.chosen.depth}/5
              </p>
              <p className="teaching_why">
                {roadmap.teaching.chosen.rationale}
              </p>
              <div className="teaching_list">
                {roadmap.teaching.approaches.map((a) => {
                  const chosen = a.code === roadmap.teaching.chosen.approach;
                  return (
                    <div
                      key={a.code}
                      className={`teaching_row${chosen ? ' teaching_row--chosen' : ''}`}
                    >
                      <span className="teaching_name">{a.name}</span>
                      <span className="teaching_bar">
                        <span
                          className="teaching_bar_fill"
                          style={{ width: `${Math.round(a.smoothed * 100)}%` }}
                        />
                      </span>
                      <span className="teaching_score">
                        {a.attempts
                          ? `${Math.round(a.mean_score * 100)}%`
                          : '—'}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
