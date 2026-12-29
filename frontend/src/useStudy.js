import { useCallback, useEffect, useRef, useState } from 'react';
import { json, readLesson, request } from './api.mjs';

const labels = { correct: 'Got it', partial: 'Partly', incorrect: 'Missed it' };

export function useStudy(subject) {
  const sessionKey = subject ? 'sia:' + subject : 'sailp_session_id';
  const retry = useRef(null);
  const [sessionId, setId] = useState(null);
  const [sessionState, setState] = useState({});
  const [roadmap, setRoadmap] = useState(null);
  const [practiceItem, setItem] = useState(null);
  const [demo, setDemo] = useState(null);
  const [messages, setMessages] = useState([
    { role: 'ai', content: "Hey! I'm SIA. What do you want to learn today?" },
  ]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');
  const pending = useRef(false);
  const append = (role, content) =>
    setMessages((prev) => [...prev, { role, content }]);

  const refresh = useCallback(async (id, signal) => {
    try {
      const data = await json(
        '/roadmap/' + encodeURIComponent(id),
        undefined,
        signal,
      );
      if (signal?.aborted || !data.roadmap_id) return;
      setRoadmap(data);
      setItem(data.practice_item || null);
      setState((prev) => ({
        ...prev,
        current_day: data.current_day ?? prev.current_day,
        day_completed: data.day_completed ?? prev.day_completed,
      }));
    } catch {
      if (!signal?.aborted)
        setError('Could not refresh the roadmap. Reload to sync.');
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function start() {
      if (signal.aborted) return;
      try {
        const data = await json(
          '/session/init',
          {
            user_name: 'Learner',
            session_id: localStorage.getItem(sessionKey),
          },
          signal,
        );
        if (signal.aborted) return;
        if (!data.session_id) throw new Error('Missing session');
        localStorage.setItem(sessionKey, data.session_id);
        setState(data);
        setItem(data.practice_item || null);
        if (data.roadmap_status === 'active')
          await refresh(data.session_id, signal);
        if (!signal.aborted) setId(data.session_id);
      } catch {
        if (!signal.aborted)
          setError(
            'Could not open your session. Check the connection and reload.',
          );
      }
    }
    queueMicrotask(start);
    return () => controller.abort();
  }, [refresh, sessionKey]);

  async function run(action, work) {
    if (!sessionId || pending.current) return false;
    pending.current = true;
    setBusy(action);
    setError('');
    try {
      await work();
      return true;
    } catch {
      setError(
        'Could not confirm the request. Reload to check saved progress.',
      );
      return false;
    } finally {
      pending.current = false;
      setBusy('');
    }
  }

  function send(text) {
    return run('chat', async () => {
      append('user', text);
      append('ai', '');
      function update(change) {
        setMessages((prev) => [...prev.slice(0, -1), change(prev.at(-1))]);
      }
      let meta;
      try {
        const response = await request(
          '/chat/stream',
          { session_id: sessionId, user_input: text },
          AbortSignal.timeout(90000),
        );
        meta = await readLesson(response.body, (token) =>
          update((last) => ({ ...last, content: last.content + token })),
        );
      } catch (err) {
        update((last) => ({
          ...last,
          content:
            last.content +
            '\nLesson interrupted. Check progress before retrying.',
        }));
        throw err;
      }
      if (meta.lesson_source)
        update((last) => ({
          ...last,
          source:
            'Lesson: ' +
            meta.lesson_source +
            ' · Check: ' +
            meta.question_source,
        }));
      setState((prev) => ({ ...prev, ...meta }));
      if (meta.demo) setDemo(meta.demo);
      if (meta.roadmap_status === 'active') await refresh(sessionId);
      // A named lesson may differ from the planner's next recommendation.
      if (meta.lesson_source && meta.practice_item) setItem(meta.practice_item);
    });
  }

  function answer(outcome, response) {
    return run('answer', async () => {
      const payload = {
        session_id: sessionId,
        practice_item_id: practiceItem.id,
        outcome,
        response,
      };
      const signature = JSON.stringify(payload);
      if (retry.current?.signature !== signature) retry.current = {signature, key: crypto.randomUUID()};
      const data = await json('/attempt', payload, undefined, retry.current.key);
      retry.current = null;
      append(
        'user',
        outcome ? labels[outcome] + ': ' + practiceItem.concept : response,
      );
      append(
        'ai',
        data.message + (data.graded_by ? ' · Graded by ' + data.graded_by : ''),
      );
      await refresh(sessionId);
      setItem(data.practice_item || null);
    });
  }

  function move(path) {
    return run('move', async () => {
      const data = await json(path, { session_id: sessionId });
      if (data.message) append('ai', data.message);
      await refresh(sessionId);
    });
  }

  function generate() {
    return run('demo', async () => {
      const data = await json('/demo/generate', {
        session_id: sessionId,
        concept: demo?.concept_slug || practiceItem?.concept_slug,
      });
      if (!data.generated_code) throw new Error('No demo');
      setDemo(data.generated_code);
    });
  }

  return {
    sessionId,
    sessionState,
    roadmap,
    practiceItem,
    messages,
    demo,
    error,
    busy,
    disabled: !sessionId || Boolean(busy),
    send,
    answer,
    move,
    generate,
  };
}
