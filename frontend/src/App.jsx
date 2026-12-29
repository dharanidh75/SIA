import Account from "./Account";
import { useState, useEffect } from 'react';
import './App.css';
import { json } from './api.mjs';
import { useStudy } from './useStudy';
import Roadmap from './Roadmap';
import Chat from './Chat';
import Workspace from './Workspace';
import News from './News';

export default function App() {
  return <Account>{subject => <Study subject={subject} />}</Account>;
}

function Study({subject}) {
  const study = useStudy(subject);
  const { sessionState, sessionId } = study;
  const [view, setView] = useState('home');
  const [newsData, setNews] = useState(null);

  useEffect(() => {
    if (view !== 'news' || !sessionId || newsData) return;
    const controller = new AbortController();
    json('/news/' + encodeURIComponent(sessionId), undefined, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setNews(data);
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setNews({ message: 'News unavailable. Please retry.' });
      });
    return () => controller.abort();
  }, [sessionId, view, newsData]);
  function fetchNews() {
    setNews(null);
  }
  return (
    <>
      <nav>
        <h1 className="header_name">SIA</h1>
        <center>
          <div className="center_option">
            {['AI class', 'Home', 'News'].map((name) => {
              const key = name.toLowerCase().replace(' ', '-');
              const isActive = view === key;
              return (
                <h1
                  key={name}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isActive}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      setView(key);
                    }
                  }}
                  className={`option_name${isActive ? ' option_name--active' : ''}`}
                  onClick={() => setView(key)}
                >
                  {name}
                </h1>
              );
            })}
          </div>
        </center>
        {subject ? <button onClick={() => window.location.reload()}>Sign out</button> : <h1 className="profile">P</h1>}
      </nav>

      {/* ── Headlines Banner ── */}
      <div className="headlines">
        <p className="headline_text">
          {newsData?.headline
            ? `📰 ${newsData.headline}`
            : sessionState.active_node_title
              ? `📚 Currently Learning: ${sessionState.active_node_title}`
              : 'Tell SIA what you want to learn to get started.'}
        </p>
      </div>

      {study.error && <p role="alert">{study.error}</p>}
      <div
        hidden={view !== 'home'}
        style={{ display: view === 'home' ? 'contents' : 'none' }}
      >
        <div className="main_container">
          <Roadmap study={study} />
          <Chat study={study} />
        </div>
      </div>
      <div style={{ display: view === 'ai-class' ? 'contents' : 'none' }}>
        <Workspace study={study} goHome={() => setView('home')} />
      </div>
      {view === 'news' && (
        <News
          newsData={newsData}
          newsLoading={!!sessionId && !newsData}
          fetchNews={fetchNews}
        />
      )}
    </>
  );
}
