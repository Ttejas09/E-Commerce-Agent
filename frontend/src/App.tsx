// App.tsx — "Warm Editorial, Human-Made" 3-Zone Anticipatory Commerce Interface
// Zone 1: "The Request" | Zone 2: "What I Understood" | Zone 3: "The Pick"

import { useState, useCallback, useEffect, useRef } from "react";
import { useAgent } from "./hooks/useAgent";
import { useVoice } from "./hooks/useVoice";
import { healthCheck } from "./lib/api";
import { TopBar } from "./components/TopBar";
import { NoticeBanner } from "./components/NoticeBanner";
import { ChatPanel } from "./components/ChatPanel";
import { FilterChips } from "./components/FilterChips";
import { ConfidenceMeter } from "./components/ConfidenceMeter";
import { SearchBudget } from "./components/SearchBudget";
import { CommitTimeline } from "./components/CommitTimeline";
import { ThePickStack } from "./components/ThePickStack";
import type { SampleRequest } from "./config/brand";
import "./App.css";

function App() {
  const [isDark, setIsDark] = useState(false);

  // Sync dark class to html document element
  useEffect(() => {
    if (isDark) {
      document.documentElement.classList.add("dark");
    } else {
      document.documentElement.classList.remove("dark");
    }
  }, [isDark]);

  const {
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
    streamText,
    finishSession,
    togglePlayPause,
    replay,
    setLastQuery,
    reset,
    clearError,
  } = useAgent({ initialMock: false });

  // Auto-detect backend health on mount: use real backend if reachable, fallback to Mock if offline
  useEffect(() => {
    healthCheck()
      .then((res) => {
        setUseMock(res.status !== "ok");
      })
      .catch(() => {
        setUseMock(true);
      });
  }, [setUseMock]);

  // Web Speech API handlers reading live stateRef via getSnapshot (no stale closures)
  const handleWordFromVoice = useCallback(
    (word: string) => {
      const snap = getSnapshot();
      if (snap.phase === "listening" || snap.phase === "committed") {
        sendWord(word);
      }
    },
    [getSnapshot, sendWord],
  );

  const handleVoiceDone = useCallback(() => {
    const snap = getSnapshot();
    if (snap.phase === "listening" || snap.phase === "committed") {
      finishSession();
    }
  }, [getSnapshot, finishSession]);

  const {
    isListening,
    isSupported: isVoiceSupported,
    interim: interimTranscript,
    toggle: toggleVoice,
  } = useVoice(handleWordFromVoice, handleVoiceDone);

  // Live typing / submit coordination refs
  const liveSyncTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const liveGenRef = useRef<number>(0);

  // Replay sample chips
  const handleSelectSample = async (sample: SampleRequest) => {
    if (isStreaming) return;
    liveGenRef.current += 1;
    if (liveSyncTimeoutRef.current) clearTimeout(liveSyncTimeoutRef.current);
    const rid = await startSession();
    if (!rid) return;
    await streamText(sample.text);
  };

  // Live typing handler for instant search-as-you-type
  const handleLiveInputChange = useCallback(
    (text: string) => {
      setLastQuery(text);
      if (isStreaming) return;
      if (liveSyncTimeoutRef.current) clearTimeout(liveSyncTimeoutRef.current);
      const myGen = ++liveGenRef.current;

      liveSyncTimeoutRef.current = setTimeout(async () => {
        if (myGen !== liveGenRef.current) return;
        const trimmed = text.trim();
        if (!trimmed) {
          if (getSnapshot().phase !== "idle") reset();
          return;
        }

        const words = trimmed.split(/\s+/).filter(Boolean);
        if (words.length === 0) return;

        const snap = getSnapshot();
        const canExtend =
          (snap.phase === "listening" || snap.phase === "committed") &&
          words.length >= snap.words.length &&
          snap.words.every((w, idx) => w === words[idx]);

        if (canExtend) {
          const delta = words.slice(snap.words.length);
          for (const w of delta) {
            if (myGen !== liveGenRef.current) return;
            await sendWord(w);
          }
          return;
        }

        // Words changed/edited: start fresh session cleanly
        const rid = await startSession();
        if (!rid || myGen !== liveGenRef.current) return;
        for (const w of words) {
          if (myGen !== liveGenRef.current) return;
          await sendWord(w);
        }
      }, 150);
    },
    [isStreaming, getSnapshot, startSession, sendWord, reset, setLastQuery],
  );

  // Typed query submit — guarantees ALL words are delivered before finishing
  const handleSubmitText = async (text: string) => {
    setLastQuery(text);
    if (isStreaming) return;
    liveGenRef.current += 1;
    if (liveSyncTimeoutRef.current) clearTimeout(liveSyncTimeoutRef.current);

    const trimmed = text.trim();
    if (!trimmed) return;
    const words = trimmed.split(/\s+/).filter(Boolean);
    if (words.length === 0) return;

    const snap = getSnapshot();
    const canExtend =
      (snap.phase === "listening" || snap.phase === "committed") &&
      words.length >= snap.words.length &&
      snap.words.every((w, idx) => w === words[idx]);

    if (canExtend) {
      const delta = words.slice(snap.words.length);
      for (const w of delta) {
        await sendWord(w);
      }
      await finishSession();
      return;
    }

    const rid = await startSession();
    if (!rid) return;
    for (const w of words) {
      await sendWord(w);
    }
    await finishSession();
  };

  const handleToggleVoice = async () => {
    const snap = getSnapshot();
    if (
      snap.phase === "idle" ||
      snap.phase === "finished" ||
      snap.phase === "error"
    ) {
      const rid = await startSession();
      if (!rid) return;
    }
    toggleVoice();
  };

  const isFinished = state.phase === "finished";

  return (
    <div className="min-h-screen w-full flex flex-col bg-paper text-ink transition-colors font-sans antialiased selection:bg-terracotta/20 selection:text-ink">
      {/* Top Header */}
      <TopBar
        useMock={useMock}
        onToggleMock={setUseMock}
        isDark={isDark}
        onToggleTheme={() => setIsDark((d) => !d)}
      />

      {/* Inline Calm Notice */}
      <NoticeBanner
        error={state.error}
        onDismiss={clearError}
        onReset={reset}
        onEnableMock={() => {
          setUseMock(true);
          clearError();
        }}
      />

      {/* Three-Zone Main Workspace: Left ("The Request") | Middle ("What I Understood") | Right ("The Pick") */}
      <main className="flex-1 w-full max-w-[1540px] mx-auto flex flex-col lg:flex-row overflow-hidden">
        {/* Zone 1: LEFT (~40% desktop) — "The Request" */}
        <section className="flex-1 flex flex-col border-b lg:border-b-0 lg:border-r border-hairline min-w-0">
          <ChatPanel
            words={state.words}
            filters={state.filters}
            supersededWords={state.superseded_words}
            supersededWordIndices={state.superseded_word_indices}
            isStreaming={isStreaming}
            isPaused={isPaused}
            playbackDelay={playbackDelay}
            interimTranscript={interimTranscript}
            isListening={isListening}
            isVoiceSupported={isVoiceSupported}
            onPlaybackDelayChange={setPlaybackDelay}
            onTogglePlayPause={togglePlayPause}
            onReplay={replay}
            onSubmitText={handleSubmitText}
            onInputChange={handleLiveInputChange}
            onToggleVoice={handleToggleVoice}
            onSelectSample={handleSelectSample}
          />
        </section>

        {/* Zone 2: MIDDLE (~30% desktop) — "What I Understood" */}
        <section className="w-full lg:w-[380px] xl:w-[420px] flex flex-col gap-5 p-6 md:p-8 border-b lg:border-b-0 lg:border-r border-hairline overflow-y-auto bg-card/30">
          <FilterChips filters={state.filters} ghostFilters={ghostFilters} />

          <ConfidenceMeter
            confidence={state.confidence}
            isCommitted={Boolean(state.committed_product)}
          />

          <SearchBudget
            searchesUsed={state.searches_used}
            reason={state.reason}
          />

          <CommitTimeline
            totalWords={state.words.length}
            commitWordIndex={state.commit_word_index}
            isFinished={isFinished}
          />
        </section>

        {/* Zone 3: RIGHT (~30% desktop) — "The Pick" */}
        <section className="w-full lg:w-[380px] xl:w-[440px] flex flex-col min-w-0 bg-card/20">
          <ThePickStack
            committedProduct={state.committed_product}
            finalProduct={state.final_product}
            topCandidates={state.top_candidates}
            isStreaming={isStreaming}
            isFinished={isFinished}
          />
        </section>
      </main>
    </div>
  );
}

export default App;
