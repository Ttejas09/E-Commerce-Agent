// useAgent — Core session lifecycle hook
// Handles sequential observe queue (word_index >= 1), commit-once discipline,
// calm ErrorResponse notices for 404/409, scripted offline Mock mode, and pause/replay.

import { useState, useCallback, useRef, useEffect } from "react";
import type {
  AgentState,
  ObserveResponse,
  FinishResponse,
  ProductSummary,
  TimelineEvent,
} from "../types/api";
import { INITIAL_AGENT_STATE } from "../types/api";
import { agentStart, agentObserve, agentFinish, ApiError } from "../lib/api";
import { mockStart, mockObserve, mockFinish } from "../lib/mock";
import type { GhostFilterItem } from "../components/FilterChips";

function generateRequestId(): string {
  return `req-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
}

export interface UseAgentOptions {
  initialMock?: boolean;
}

export function useAgent(options: UseAgentOptions = {}) {
  const envMock =
    import.meta.env.VITE_USE_MOCK !== undefined
      ? import.meta.env.VITE_USE_MOCK === "true"
      : false;
  const defaultMock = options.initialMock ?? envMock;
  const [useMock, setUseMock] = useState(defaultMock);
  const [state, setState] = useState<AgentState>(INITIAL_AGENT_STATE);
  const [ghostFilters, setGhostFilters] = useState<GhostFilterItem[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [playbackDelay, setPlaybackDelay] = useState(250); // 150-700ms

  // Internal synchronous refs (never written during render!)
  const stateRef = useRef<AgentState>(INITIAL_AGENT_STATE);
  const useMockRef = useRef<boolean>(defaultMock);
  const queueRef = useRef<Promise<void>>(Promise.resolve());
  const sessionSeqRef = useRef<number>(0);
  const pendingStartRef = useRef<Promise<string | null> | null>(null);
  const isPausedRef = useRef<boolean>(false);
  const hasCommittedRef = useRef<boolean>(false);
  const committedProductRef = useRef<ProductSummary | null>(null);
  const committedWordIndexRef = useRef<number | null>(null);
  const lastTextRef = useRef<string>("");

  useEffect(() => {
    useMockRef.current = useMock;
  }, [useMock]);

  useEffect(() => {
    isPausedRef.current = isPaused;
  }, [isPaused]);

  const commitState = useCallback((next: AgentState) => {
    stateRef.current = next;
    setState(next);
  }, []);

  const getSnapshot = useCallback((): AgentState => {
    return stateRef.current;
  }, []);

  const clearError = useCallback(() => {
    const next = { ...stateRef.current, error: null };
    commitState(next);
  }, [commitState]);

  const reset = useCallback(() => {
    sessionSeqRef.current += 1;
    pendingStartRef.current = null;
    queueRef.current = Promise.resolve();
    hasCommittedRef.current = false;
    committedProductRef.current = null;
    committedWordIndexRef.current = null;
    isPausedRef.current = false;
    setIsStreaming(false);
    setIsPaused(false);
    setGhostFilters([]);
    commitState(INITIAL_AGENT_STATE);
  }, [commitState]);

  // Format error messages into calm human copy
  const handleApiError = useCallback(
    (err: unknown) => {
      let message = "Something went wrong while connecting to the agent.";
      if (err instanceof ApiError) {
        if (err.status === 404) {
          message = "Your session expired or was not found. Feel free to start a new request.";
        } else if (err.status === 409) {
          message = "A sequence conflict occurred (words arrived out of order). Session refreshed.";
        } else {
          message = err.detail || `Agent returned notice [${err.error_code}].`;
        }
      } else if (err instanceof Error) {
        if (err.message.includes("Failed to fetch") || err.message.includes("NetworkError")) {
          message = "Unable to reach local agent at port 8000. Try enabling Mock mode above.";
        } else {
          message = err.message;
        }
      }
      commitState({ ...stateRef.current, phase: "error", error: message });
    },
    [commitState],
  );

  // Start new session
  const startSession = useCallback(async (): Promise<string | null> => {
    reset();
    const mySeq = sessionSeqRef.current;
    const request_id = generateRequestId();

    const nextState: AgentState = {
      ...INITIAL_AGENT_STATE,
      phase: "listening",
      request_id,
      words: [],
      word_index: 0,
      timeline: [],
      scoring: null,
      superseded_words: [],
      superseded_word_indices: [],
      error: null,
    };
    commitState(nextState);

    try {
      if (useMockRef.current) {
        await mockStart(request_id);
      } else {
        await agentStart({ request_id });
      }
    } catch (err: unknown) {
      if (mySeq !== sessionSeqRef.current) return null;
      handleApiError(err);
      return null;
    }

    if (mySeq !== sessionSeqRef.current) return null;
    return request_id;
  }, [reset, commitState, handleApiError]);

  // Send single word through sequential queue (word_index starts at 1)
  const sendWord = useCallback(
    (word: string, expectedSeq?: number): Promise<ObserveResponse | null> => {
      const targetSeq = expectedSeq ?? sessionSeqRef.current;
      return new Promise((resolve) => {
        queueRef.current = queueRef.current.then(async () => {
          if (targetSeq !== sessionSeqRef.current) {
            resolve(null);
            return;
          }

          // Handle pause cleanly
          while (isPausedRef.current && targetSeq === sessionSeqRef.current) {
            await new Promise((r) => setTimeout(r, 100));
          }

          if (targetSeq !== sessionSeqRef.current) {
            resolve(null);
            return;
          }

          const s = stateRef.current;
          if ((s.phase !== "listening" && s.phase !== "committed") || !s.request_id) {
            resolve(null);
            return;
          }

          const newWordIndex = s.word_index + 1; // starts at 1
          const newWords = [...s.words, word];
          lastTextRef.current = newWords.join(" ");

          try {
            let response: ObserveResponse;
            if (useMockRef.current) {
              response = await mockObserve(word, newWordIndex);
            } else {
              response = await agentObserve({
                request_id: s.request_id,
                word,
                word_index: newWordIndex,
                is_final: false,
              });
            }

            if (targetSeq !== sessionSeqRef.current) {
              resolve(null);
              return;
            }

            // Detect superseded slot values (ghost chips + transcript word indices)
            const newlySupersededTokens: string[] = [];
            const newlySupersededIndices: number[] = [];
            const newGhosts: GhostFilterItem[] = [];
            const slotKeys = [
              "category",
              "colour",
              "size",
              "brand",
              "max_price",
              "min_price",
            ] as const;

            for (const key of slotKeys) {
              const prev = s.filters[key];
              const curr = response.filters[key];
              const isSupersededSlot =
                prev &&
                (!curr || String(prev.value).toLowerCase() !== String(curr.value).toLowerCase());
              if (isSupersededSlot && prev) {
                const rawProv = prev.provenance.filter((p) => !p.startsWith("inferred"));
                newlySupersededTokens.push(...rawProv);
                const spanLen = rawProv.length;
                if (spanLen > 0 && prev.word_index >= 1) {
                  for (let k = Math.max(1, prev.word_index - spanLen + 1); k <= prev.word_index; k++) {
                    newlySupersededIndices.push(k);
                  }
                }
                newGhosts.push({
                  slot: key,
                  value: prev.value,
                });
              }
            }

            if (newGhosts.length > 0) {
              setGhostFilters((prev) => [...prev, ...newGhosts]);
            }

            const updatedSuperseded = Array.from(
              new Set([...s.superseded_words, ...newlySupersededTokens]),
            );
            const updatedSupersededIndices = Array.from(
              new Set([...s.superseded_word_indices, ...newlySupersededIndices]),
            );

            // Build real-time Decision Journey timeline entries
            const addedEvents: TimelineEvent[] = [];
            const now = Date.now();
            const cleanWord = word.toLowerCase().replace(/[,.\-!?;:'"]/g, "");
            const slotSummaryParts: string[] = [];

            for (const key of slotKeys) {
              const prev = s.filters[key];
              const curr = response.filters[key];
              if (curr && (!prev || String(prev.value) !== String(curr.value))) {
                const action = prev ? `${prev.value} → ${curr.value}` : String(curr.value);
                slotSummaryParts.push(`${key}: ${action}`);
              }
            }

            if (newGhosts.length > 0 || /^(wait|oops|sorry|actually|instead|nahi|make|mean|meant|change)$/.test(cleanWord)) {
              addedEvents.push({
                id: `evt-corr-${newWordIndex}`,
                word_index: newWordIndex,
                word,
                type: "correction",
                description:
                  slotSummaryParts.length > 0
                    ? `Updated ${slotSummaryParts.join(", ")}`
                    : `Revision cue ("${word}") — holding lock briefly`,
                confidence: response.confidence,
                timestamp: now,
              });
            } else if (slotSummaryParts.length > 0) {
              addedEvents.push({
                id: `evt-filter-${newWordIndex}`,
                word_index: newWordIndex,
                word,
                type: "filter",
                description: slotSummaryParts.join(", "),
                confidence: response.confidence,
                timestamp: now,
              });
            }

            if (response.searches_used > s.searches_used) {
              const candCount = response.top_candidates.length;
              addedEvents.push({
                id: `evt-search-${newWordIndex}`,
                word_index: newWordIndex,
                word,
                type: "search",
                description:
                  candCount === 1
                    ? `Search #${response.searches_used} → narrowed to 1 unique match (${Math.round(response.confidence * 100)}%)`
                    : candCount > 1
                      ? `Search #${response.searches_used} → narrowed to ${candCount}+ candidates (${Math.round(response.confidence * 100)}%)`
                      : `Search #${response.searches_used} → 0 exact matches so far`,
                confidence: response.confidence,
                timestamp: now,
              });
            }

            // COMMIT-ONCE DISCIPLINE
            let activeCommitProduct = s.committed_product;
            let activeCommitIndex = s.commit_word_index;

            if (response.commit && !hasCommittedRef.current) {
              hasCommittedRef.current = true;
              activeCommitProduct = response.committed_product;
              activeCommitIndex = newWordIndex;
              committedProductRef.current = response.committed_product;
              committedWordIndexRef.current = newWordIndex;
              addedEvents.push({
                id: `evt-commit-${newWordIndex}`,
                word_index: newWordIndex,
                word,
                type: "commit",
                description: `Committed early: ${response.committed_product?.title ?? response.commit} (${Math.round(response.confidence * 100)}% conf)`,
                confidence: response.confidence,
                timestamp: now,
              });
            }

            const nextState: AgentState = {
              ...s,
              words: newWords,
              word_index: newWordIndex,
              filters: response.filters,
              confidence: response.confidence,
              searches_used: response.searches_used,
              searches_remaining: response.searches_remaining,
              top_candidates: response.top_candidates,
              reason: response.reason,
              timeline: [...s.timeline, ...addedEvents],
              superseded_words: updatedSuperseded,
              superseded_word_indices: updatedSupersededIndices,
              committed_product: activeCommitProduct,
              commit_word_index: activeCommitIndex,
              phase: hasCommittedRef.current ? "committed" : "listening",
            };
            commitState(nextState);
            resolve(response);
          } catch (err: unknown) {
            if (targetSeq !== sessionSeqRef.current) {
              resolve(null);
              return;
            }
            handleApiError(err);
            resolve(null);
          }
        });
      });
    },
    [commitState, handleApiError],
  );

  // Finish session
  const finishSession = useCallback(
    async (expectedSeq?: number): Promise<FinishResponse | null> => {
      const targetSeq = expectedSeq ?? sessionSeqRef.current;
      return new Promise((resolve) => {
        queueRef.current = queueRef.current.then(async () => {
          if (targetSeq !== sessionSeqRef.current) {
            resolve(null);
            return;
          }

          const s = stateRef.current;
          if (!s.request_id || s.phase === "finished") {
            resolve(null);
            return;
          }

          commitState({ ...s, phase: "processing" });

          try {
            let response: FinishResponse;
            if (useMockRef.current) {
              response = await mockFinish();
            } else {
              response = await agentFinish({ request_id: s.request_id });
            }

            if (targetSeq !== sessionSeqRef.current) {
              resolve(null);
              return;
            }

            const totalWords = s.word_index;
            const commitWord = committedWordIndexRef.current;
            const wasCommitted = committedProductRef.current !== null;
            const isRevisedAtFinish =
              wasCommitted &&
              response.product !== null &&
              response.product_id !== committedProductRef.current?.product_id;

            const wordsRemaining =
              !isRevisedAtFinish && commitWord !== null
                ? Math.max(0, totalWords - commitWord)
                : 0;
            const earlinessShare =
              !isRevisedAtFinish && totalWords > 0 && commitWord !== null
                ? wordsRemaining / totalWords
                : 0;

            const finishEvent: TimelineEvent = {
              id: `evt-finish-${totalWords}`,
              word_index: totalWords,
              word: s.words[s.words.length - 1] ?? "",
              type: "finish",
              description: isRevisedAtFinish
                ? `Revised at end → ${response.product?.title ?? response.product_id}`
                : wasCommitted && response.searches_used === s.searches_used
                  ? `Confirmed early commit (${response.searches_used} total search${response.searches_used === 1 ? "" : "es"}, 0 wasted)`
                  : response.reason ||
                    (response.product
                      ? `Finalized ${response.product.title} at end of request`
                      : "Search complete"),
              confidence: response.confidence,
              timestamp: Date.now(),
            };

            const nextCandidates =
              response.top_candidates && response.top_candidates.length > 0
                ? response.top_candidates
                : s.top_candidates;

            const finishedState: AgentState = {
              ...s,
              phase: "finished",
              filters: response.filters,
              confidence: response.confidence,
              searches_used: response.searches_used,
              top_candidates: nextCandidates,
              final_product: response.product,
              timeline: [...s.timeline, finishEvent],
              scoring: {
                total_words: totalWords,
                commit_word: commitWord,
                words_saved: wordsRemaining,
                earliness_share: earlinessShare,
                wrong_commits: isRevisedAtFinish ? 1 : 0,
                searches: response.searches_used,
                wasted_searches: Math.max(0, response.searches_used - 1),
                score: Math.round(
                  (0.4 + 0.6 * earlinessShare - (isRevisedAtFinish ? 1.0 : 0)) * 100,
                ),
                is_correct: !isRevisedAtFinish && Boolean(response.product),
              },
              reason:
                response.reason ||
                (isRevisedAtFinish
                  ? "Revised after your last words"
                  : response.product
                    ? "Locked in final product"
                    : "Search complete"),
            };
            commitState(finishedState);
            setIsStreaming(false);
            resolve(response);
          } catch (err: unknown) {
            if (targetSeq !== sessionSeqRef.current) {
              resolve(null);
              return;
            }
            handleApiError(err);
            setIsStreaming(false);
            resolve(null);
          }
        });
      });
    },
    [commitState, handleApiError],
  );

  // Stream full text word-by-word at controllable pace
  const streamText = useCallback(
    async (text: string, customDelay?: number) => {
      const mySeq = sessionSeqRef.current;
      lastTextRef.current = text;
      isPausedRef.current = false;
      setIsStreaming(true);
      setIsPaused(false);
      const delay = customDelay ?? playbackDelay;
      const words = text.trim().split(/\s+/).filter(Boolean);
      if (words.length === 0) {
        if (mySeq === sessionSeqRef.current) setIsStreaming(false);
        return;
      }

      for (let i = 0; i < words.length; i++) {
        if (mySeq !== sessionSeqRef.current) return;
        const res = await sendWord(words[i], mySeq);
        if (res === null && mySeq !== sessionSeqRef.current) return;
        if (delay > 0 && i < words.length - 1) {
          await new Promise((r) => setTimeout(r, delay));
        }
      }

      if (mySeq === sessionSeqRef.current) {
        await finishSession(mySeq);
        if (mySeq === sessionSeqRef.current) {
          setIsStreaming(false);
        }
      }
    },
    [playbackDelay, sendWord, finishSession],
  );

  // Send a single live word as typed or dictated, auto-starting a session if needed
  const sendLiveWord = useCallback(
    async (word: string): Promise<ObserveResponse | null> => {
      const clean = word.trim();
      if (!clean) return null;

      if (pendingStartRef.current) {
        const rid = await pendingStartRef.current;
        if (!rid) return null;
        return sendWord(clean, sessionSeqRef.current);
      }

      const s = stateRef.current;
      if (
        !s.request_id ||
        s.phase === "idle" ||
        s.phase === "finished" ||
        s.phase === "error"
      ) {
        const startPromise = startSession().finally(() => {
          if (pendingStartRef.current === startPromise) {
            pendingStartRef.current = null;
          }
        });
        pendingStartRef.current = startPromise;
        const rid = await startPromise;
        if (!rid) return null;
      }

      return sendWord(clean, sessionSeqRef.current);
    },
    [startSession, sendWord],
  );

  const togglePlayPause = useCallback(() => {
    setIsPaused((p) => {
      const next = !p;
      isPausedRef.current = next;
      return next;
    });
  }, []);

  const setLastQuery = useCallback((text: string) => {
    lastTextRef.current = text;
  }, []);

  const replay = useCallback(async () => {
    if (isStreaming) return;
    const textToReplay =
      lastTextRef.current.trim() || stateRef.current.words.join(" ").trim();
    if (!textToReplay) return;
    lastTextRef.current = textToReplay;
    const rid = await startSession();
    if (!rid) return;
    await streamText(textToReplay);
  }, [isStreaming, startSession, streamText]);

  return {
    state,
    getSnapshot,
    useMock,
    setUseMock,
    ghostFilters,
    isStreaming,
    isPaused,
    playbackDelay,
    setPlaybackDelay,
    startSession,
    sendWord,
    sendLiveWord,
    streamText,
    finishSession,
    togglePlayPause,
    replay,
    setLastQuery,
    reset,
    clearError,
  };
}
