export default function News({ newsData, newsLoading, fetchNews }) {
  return (
    <div className="full_view news_view">
      {newsLoading ? (
        <div className="news_loading">
          <div className="bubble ai loading" style={{ alignSelf: 'center' }}>
            <span />
            <span />
            <span />
          </div>
          <p style={{ color: '#555', marginTop: '12px' }}>
            Fetching latest updates...
          </p>
        </div>
      ) : newsData && (newsData.articles || []).length > 0 ? (
        <div className="news_grid_wrapper">
          {/* Headline row */}
          <div className="news_headline_card">
            <span className="news_headline_tag">TOP STORY</span>
            <p className="news_headline_main">{newsData.headline}</p>
          </div>

          {/* 3x3 grid (8 articles) */}
          <div className="news_grid">
            {(newsData.articles || []).slice(0, 8).map((article, i) => {
              const url = /^https?:\/\//i.test(article.url)
                ? article.url
                : undefined;
              const Card = url ? 'a' : 'div';
              return (
                <Card
                  key={i}
                  className="news_card"
                  href={url}
                  target={url ? '_blank' : undefined}
                  rel={url ? 'noreferrer' : undefined}
                >
                  <span className="news_card_tag">{article.tag}</span>
                  <p className="news_card_title">{article.title}</p>
                  <p className="news_card_summary">{article.summary}</p>
                  <span className="news_card_source">{article.source}</span>
                </Card>
              );
            })}
          </div>

          <button className="news_refresh_btn" onClick={fetchNews}>
            Refresh
          </button>
        </div>
      ) : (
        <div className="news_placeholder">
          <div className="news_placeholder_icon">
            <svg
              width="32"
              height="32"
              viewBox="0 0 24 24"
              fill="none"
              stroke="#9e0000"
              strokeWidth="1.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-2 2Zm0 0a2 2 0 0 1-2-2v-9c0-1.1.9-2 2-2h2" />
              <path d="M18 14h-8M15 18h-5M10 6h8v4h-8V6Z" />
            </svg>
          </div>
          <p className="news_placeholder_text">
            {newsData?.message || 'News not loaded yet.'}
          </p>
          <span className="news_placeholder_sub">
            Headlines follow the concepts in the milestone you are on, so they
            change as you move through the roadmap.
          </span>
          <button
            className="start_learning_btn"
            style={{ marginTop: '20px' }}
            onClick={fetchNews}
          >
            Load News
          </button>
        </div>
      )}
    </div>
  );
}
