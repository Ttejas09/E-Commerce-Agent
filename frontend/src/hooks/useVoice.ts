// useVoice — Web Speech API for voice input
// Streams recognized words to the agent via ref-backed callbacks (no stale closures)

import { useState, useCallback, useRef, useEffect } from "react";

interface SpeechRecognitionEvent extends Event {
  results: SpeechRecognitionResultList;
  resultIndex: number;
}

interface SpeechRecognitionResultList {
  length: number;
  item(index: number): SpeechRecognitionResult;
  [index: number]: SpeechRecognitionResult;
}

interface SpeechRecognitionResult {
  isFinal: boolean;
  length: number;
  item(index: number): SpeechRecognitionAlternative;
  [index: number]: SpeechRecognitionAlternative;
}

interface SpeechRecognitionAlternative {
  transcript: string;
  confidence: number;
}

interface SpeechRecognition extends EventTarget {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((event: SpeechRecognitionEvent) => void) | null;
  onerror: ((event: Event & { error: string }) => void) | null;
  onend: (() => void) | null;
  onstart: (() => void) | null;
}

declare global {
  interface Window {
    SpeechRecognition: new () => SpeechRecognition;
    webkitSpeechRecognition: new () => SpeechRecognition;
  }
}

const SILENCE_AUTO_SEND_MS = 1500;

export function useVoice(onWord: (word: string) => void, onDone: () => void) {
  const [isListening, setIsListening] = useState(false);
  const [isSupported] = useState(() =>
    typeof window !== "undefined" &&
    Boolean(window.SpeechRecognition || window.webkitSpeechRecognition),
  );
  const [interim, setInterim] = useState("");
  const recognitionRef = useRef<SpeechRecognition | null>(null);
  const sentIndexRef = useRef<number>(0);
  const currentTokensRef = useRef<string[]>([]);
  const doneFiredRef = useRef<boolean>(false);
  const silenceTimerRef = useRef<number | null>(null);
  const onWordRef = useRef(onWord);
  const onDoneRef = useRef(onDone);

  useEffect(() => {
    onWordRef.current = onWord;
    onDoneRef.current = onDone;
  }, [onWord, onDone]);

  const clearSilenceTimer = useCallback(() => {
    if (silenceTimerRef.current !== null) {
      window.clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      clearSilenceTimer();
      try {
        recognitionRef.current?.abort();
      } catch {
        /* ignore cleanup abort */
      }
    };
  }, [clearSilenceTimer]);

  const flushRemainingWords = useCallback(() => {
    const tokens = currentTokensRef.current;
    while (sentIndexRef.current < tokens.length) {
      const w = tokens[sentIndexRef.current];
      if (w) onWordRef.current(w);
      sentIndexRef.current++;
    }
    setInterim("");
  }, []);

  const triggerDoneOnce = useCallback(() => {
    if (!doneFiredRef.current) {
      doneFiredRef.current = true;
      onDoneRef.current();
    }
  }, []);

  const stop = useCallback(
    (options?: { suppressDone?: boolean }) => {
      clearSilenceTimer();
      if (options?.suppressDone) {
        doneFiredRef.current = true;
      }
      const active = recognitionRef.current;
      recognitionRef.current = null;
      if (active) {
        active.onresult = null;
        active.onerror = null;
        active.onend = null;
        try {
          active.stop();
        } catch {
          try {
            active.abort();
          } catch {
            /* ignore stop error */
          }
        }
      }
      setIsListening(false);
      flushRemainingWords();
      if (!options?.suppressDone) {
        triggerDoneOnce();
      }
    },
    [clearSilenceTimer, flushRemainingWords, triggerDoneOnce],
  );

  const start = useCallback(() => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return;

    clearSilenceTimer();
    const prev = recognitionRef.current;
    recognitionRef.current = null;
    if (prev) {
      prev.onresult = null;
      prev.onerror = null;
      prev.onend = null;
      try {
        prev.abort();
      } catch {
        /* ignore prior instance abort */
      }
    }

    const recognition = new SR();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-IN";

    sentIndexRef.current = 0;
    currentTokensRef.current = [];
    doneFiredRef.current = false;
    setInterim("");

    recognition.onstart = () => {
      setIsListening(true);
    };

    recognition.onresult = (event: SpeechRecognitionEvent) => {
      let finalizedText = "";
      let interimText = "";

      for (let i = 0; i < event.results.length; i++) {
        const result = event.results[i];
        if (result.isFinal) {
          finalizedText += result[0].transcript + " ";
        } else {
          interimText += result[0].transcript + " ";
        }
      }

      const allTokens = (finalizedText + " " + interimText)
        .trim()
        .split(/\s+/)
        .filter(Boolean);
      const finalTokens = finalizedText.trim().split(/\s+/).filter(Boolean);

      currentTokensRef.current = allTokens;

      // Safe count: all finalized tokens + any token already followed by another spoken word
      const safeCount = Math.max(
        finalTokens.length,
        allTokens.length > 1 ? allTokens.length - 1 : 0,
      );

      while (sentIndexRef.current < safeCount) {
        const word = allTokens[sentIndexRef.current];
        if (word) {
          onWordRef.current(word);
        }
        sentIndexRef.current++;
      }

      const remaining = allTokens.slice(sentIndexRef.current).join(" ");
      setInterim(remaining);

      // Auto-send & finish once user stops speaking cleanly
      if (allTokens.length > 0) {
        clearSilenceTimer();
        silenceTimerRef.current = window.setTimeout(() => {
          stop({ suppressDone: false });
        }, SILENCE_AUTO_SEND_MS);
      }
    };

    recognition.onerror = (event: Event & { error: string }) => {
      console.warn("Speech recognition notice:", event.error);
      if (event.error !== "no-speech") {
        clearSilenceTimer();
        recognitionRef.current = null;
        setIsListening(false);
      }
    };

    recognition.onend = () => {
      clearSilenceTimer();
      recognitionRef.current = null;
      setIsListening(false);
      flushRemainingWords();
      triggerDoneOnce();
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch (e) {
      console.error("Failed to start speech recognition:", e);
      clearSilenceTimer();
      recognitionRef.current = null;
      setIsListening(false);
    }
  }, [clearSilenceTimer, flushRemainingWords, stop, triggerDoneOnce]);

  const toggle = useCallback(() => {
    if (isListening) {
      stop({ suppressDone: false });
    } else {
      start();
    }
  }, [isListening, start, stop]);

  return { isListening, isSupported, interim, start, stop, toggle };
}
