import { useState, useRef, useEffect } from 'react';

export default function Chat({ study }) {
  const { sessionState, messages, practiceItem } = study;
  const [query, setQuery] = useState('');
  const [answerText, setAnswerText] = useState('');
  const chatLoading = study.busy === 'chat';
  const answering = study.disabled;
  const bottomRef = useRef(null);
  const textareaRef = useRef(null);
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ block: 'end' });
  }, [messages]);
  useEffect(() => {
    if (!study.disabled) textareaRef.current?.focus();
  }, [study.disabled]);
  async function sendMessage() {
    if (study.disabled || !query.trim()) return;
    const text = query.trim();
    setQuery('');
    textareaRef.current.style.height = 'auto';
    if (!(await study.send(text))) setQuery(text);
  }
  async function sendAnswer(outcome) {
    if (!answering && (await study.answer(outcome, undefined)))
      setAnswerText('');
  }
  async function sendWrittenAnswer() {
    if (
      !answering &&
      answerText.trim() &&
      (await study.answer(undefined, answerText.trim()))
    )
      setAnswerText('');
  }
  const handleDayComplete = () => study.move('/day/complete');
  return (
    <div className="chatbot_container">
      <div className="chatbot_header">
        <h1 className="chatbot_box">CHATBOT</h1>
        {sessionState.active_node_title && (
          <div className="day_status">
            <span className="day_label">Day {sessionState.current_day}</span>
            {!sessionState.day_completed ? (
              <button
                className="day_complete_btn"
                disabled={study.disabled}
                onClick={handleDayComplete}
              >
                Mark Done ✓
              </button>
            ) : (
              <span className="day_done_badge">Day Complete ✓</span>
            )}
          </div>
        )}
      </div>

      <div className="messages_area">
        {messages.map((msg, i) => (
          <div key={i} className={`bubble ${msg.role}`}>
            {msg.content}
            {msg.source && <small> · {msg.source}</small>}
          </div>
        ))}
        {chatLoading && (
          <div className="bubble ai loading">
            <span />
            <span />
            <span />
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {practiceItem && (
        <div className="answer_bar">
          <p className="answer_prompt">
            <span className="answer_concept">{practiceItem.concept}</span>
            {practiceItem.approach_name && (
              <span className="answer_approach">
                {practiceItem.approach_name} · depth {practiceItem.depth}/5
              </span>
            )}
            <span className="answer_difficulty">
              difficulty {practiceItem.difficulty}/5
            </span>
          </p>
          <p className="answer_question">{practiceItem.prompt}</p>
          <textarea
            className="answer_input"
            rows={2}
            placeholder="Answer in your own words — SIA grades it."
            maxLength={4000}
            value={answerText}
            disabled={answering}
            onChange={(e) => setAnswerText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendWrittenAnswer();
              }
            }}
          />
          <div className="answer_btns">
            <button
              className="answer_btn answer_btn--check"
              disabled={answering || !answerText.trim()}
              onClick={sendWrittenAnswer}
            >
              Check answer
            </button>
            <span className="answer_or">or judge it yourself</span>
            <button
              className="answer_btn"
              disabled={answering}
              onClick={() => sendAnswer('correct')}
            >
              Got it
            </button>
            <button
              className="answer_btn"
              disabled={answering}
              onClick={() => sendAnswer('partial')}
            >
              Partly
            </button>
            <button
              className="answer_btn answer_btn--miss"
              disabled={answering}
              onClick={() => sendAnswer('incorrect')}
            >
              Missed it
            </button>
          </div>
        </div>
      )}

      <center>
        <div className="chat_input_wrapper">
          <textarea
            ref={textareaRef}
            autoFocus
            className="query_box"
            placeholder={
              chatLoading ? 'SIA is thinking...' : 'chat with SIA...'
            }
            maxLength={2000}
            value={query}
            rows={1}
            disabled={study.disabled}
            onChange={(e) => {
              setQuery(e.target.value);
              e.target.style.height = 'auto';
              e.target.style.height =
                Math.min(e.target.scrollHeight, 140) + 'px';
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                sendMessage();
              }
            }}
          />
          <div className="chat_toolbar">
            <div />
            <button
              aria-label="Send message"
              className="send_btnf"
              onClick={sendMessage}
              disabled={study.disabled || !query.trim()}
            >
              {chatLoading ? (
                '...'
              ) : (
                <svg
                  width="13"
                  height="13"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <line x1="12" y1="19" x2="12" y2="5" />
                  <polyline points="5 12 12 5 19 12" />
                </svg>
              )}
            </button>
          </div>
        </div>
      </center>
    </div>
  );
}
