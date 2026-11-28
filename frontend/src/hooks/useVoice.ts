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
  const onWordRef = useRef(onWord);
  const onDoneRef = useRef(onDone);

  useEffect(() => {
    onWordRef.current = onWord;
    onDoneRef.current = onDone;
  }, [onWord, onDone]);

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

  const start = useCallback(() => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return;

    try {
      recognitionRef.current?.abort();
    } catch {
      /* ignore prior instance abort */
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
    };

    recognition.onerror = (event: Event & { error: string }) => {
      console.warn("Speech recognition notice:", event.error);
      if (event.error !== "no-speech") {
        setIsListening(false);
      }
    };

    recognition.onend = () => {
      setIsListening(false);
      flushRemainingWords();
      triggerDoneOnce();
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch (e) {
      console.error("Failed to start speech recognition:", e);
      setIsListening(false);
    }
  }, [flushRemainingWords, triggerDoneOnce]);

  const stop = useCallback(() => {
    try {
      recognitionRef.current?.stop();
    } catch {
      /* ignore stop error */
    }
    setIsListening(false);
    flushRemainingWords();
    triggerDoneOnce();
  }, [flushRemainingWords, triggerDoneOnce]);

  const toggle = useCallback(() => {
    if (isListening) {
      stop();
    } else {
      start();
    }
  }, [isListening, start, stop]);

  return { isListening, isSupported, interim, start, stop, toggle };
}
