// CommitTimeline — Progress bar of request words showing real early commits vs end-of-request selection
// Never shows a fake early lock when commitWordIndex is null

interface CommitTimelineProps {
  totalWords: number;
  commitWordIndex: number | null;
  isFinished: boolean;
  hasFinalProduct?: boolean;
}

export function CommitTimeline({
  totalWords,
  commitWordIndex,
  isFinished,
  hasFinalProduct = false,
}: CommitTimelineProps) {
  if (totalWords <= 1) return null;

  const hasEarlyCommit = commitWordIndex !== null;
  const wordsRemaining = hasEarlyCommit
    ? Math.max(0, totalWords - commitWordIndex)
    : 0;
  const earlinessShare =
    totalWords > 0 && hasEarlyCommit ? (wordsRemaining / totalWords) * 100 : 0;

  const commitPercentage = hasEarlyCommit
    ? Math.min(100, Math.round((commitWordIndex / totalWords) * 100))
    : isFinished && hasFinalProduct
      ? 100
      : 0;

  return (
    <div className="flex flex-col gap-1.5 p-3 rounded-xl border border-hairline bg-card/60">
      <div className="flex items-center justify-between text-xs">
        <span className="font-mono text-[11px] uppercase tracking-wider text-mutedInk">
          Commit Timeline
        </span>
        <span className="font-mono text-[11px] text-ink font-semibold">
          {hasEarlyCommit ? (
            <span className="text-commitGreen">
              {wordsRemaining > 0
                ? `⚡ Early lock at word ${commitWordIndex} of ${totalWords}`
                : `Locked at word ${commitWordIndex} of ${totalWords}`}
            </span>
          ) : isFinished && hasFinalProduct ? (
            <span className="text-terracotta">
              Finalized at word {totalWords} of {totalWords}
            </span>
          ) : (
            <span className="text-mutedInk">
              Word {totalWords} — awaiting unique lock
            </span>
          )}
        </span>
      </div>

      {/* Progress Track */}
      <div className="relative h-2 w-full rounded-full bg-hairline overflow-visible my-1">
        {(hasEarlyCommit || (isFinished && hasFinalProduct)) && (
          <div
            className={`h-full rounded-full ${
              hasEarlyCommit ? "bg-commitGreen" : "bg-saffron"
            }`}
            style={{ width: `${commitPercentage}%` }}
          />
        )}

        {(hasEarlyCommit || (isFinished && hasFinalProduct)) && (
          <div
            className={`absolute top-1/2 -translate-y-1/2 -translate-x-1/2 w-4 h-4 rounded-full bg-card border-2 flex items-center justify-center shadow-xs ${
              hasEarlyCommit ? "border-commitGreen" : "border-saffron"
            }`}
            style={{ left: `${commitPercentage}%` }}
            title={
              hasEarlyCommit
                ? `Early commit at word #${commitWordIndex}`
                : `Selected after full request at word #${totalWords}`
            }
          >
            <div
              className={`w-1.5 h-1.5 rounded-full ${
                hasEarlyCommit ? "bg-commitGreen" : "bg-saffron"
              }`}
            />
          </div>
        )}
      </div>

      {/* Earliness / Finalization Callout */}
      {hasEarlyCommit ? (
        <div className="flex items-center justify-between text-[11px]">
          <span className="font-mono text-commitGreen font-medium">
            ⚡ Committed with {wordsRemaining}{" "}
            {wordsRemaining === 1 ? "word" : "words"} to spare (
            {earlinessShare.toFixed(0)}% early)
          </span>
          {isFinished && (
            <span className="font-sans text-[11px] text-mutedInk">
              Earliness bonus earned
            </span>
          )}
        </div>
      ) : isFinished && hasFinalProduct ? (
        <div className="flex items-center justify-between text-[11px]">
          <span className="font-mono text-mutedInk">
            Waited for full query (0 premature commits)
          </span>
        </div>
      ) : null}
    </div>
  );
}
