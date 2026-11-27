// ThePickStack — Zone 3: "The Pick"
// Candidate narrowing funnel, committed card with stamp, side-by-side revised comparison,
// runner-up rationale, and live "How It Picked & Finalized" Decision Journey trace.

import { motion, AnimatePresence } from "framer-motion";
import type { ProductSummary, TimelineEvent } from "../types/api";
import { ProductCard, ProductCardSkeleton } from "./ProductCard";

interface ThePickStackProps {
  committedProduct: ProductSummary | null;
  finalProduct: ProductSummary | null;
  topCandidates: ProductSummary[];
  timeline?: TimelineEvent[];
  commitWordIndex?: number | null;
  totalWords?: number;
  searchesUsed?: number;
  isStreaming: boolean;
  isFinished: boolean;
}

export function ThePickStack({
  committedProduct,
  finalProduct,
  topCandidates,
  timeline = [],
  commitWordIndex = null,
  totalWords = 0,
  searchesUsed = 0,
  isStreaming,
  isFinished,
}: ThePickStackProps) {
  const isRevised =
    isFinished &&
    committedProduct !== null &&
    finalProduct !== null &&
    finalProduct.product_id !== committedProduct.product_id;

  const hasPick = committedProduct !== null || finalProduct !== null;
  const hasEarlyCommit = commitWordIndex !== null && !isRevised;
  const runnerUps =
    finalProduct !== null
      ? topCandidates.filter((c) => c.product_id !== finalProduct.product_id).slice(0, 2)
      : [];

  return (
    <div className="flex flex-col h-full p-6 md:p-8 overflow-hidden">
      {/* Zone Header */}
      <div className="flex items-center justify-between pb-3 border-b border-hairline shrink-0">
        <div className="flex items-baseline gap-2">
          <span className="font-mono text-[11px] uppercase tracking-wider text-mutedInk">
            The Pick
          </span>
          <span className="font-serif italic text-sm text-ink truncate max-w-[190px] sm:max-w-none">
            {isRevised
              ? "Revised after your last words"
              : isFinished && hasEarlyCommit
                ? "Early commit confirmed"
                : isFinished
                  ? "Finalized after full query"
                  : committedProduct
                    ? "Locked in early — listening"
                    : topCandidates.length > 0
                      ? `Narrowing ${topCandidates.length} matches`
                      : "Gathering constraints"}
          </span>
        </div>

        {hasPick && !isRevised && (
          <span
            className={`inline-flex items-center gap-1 text-[11px] font-mono font-semibold shrink-0 ${
              hasEarlyCommit ? "text-commitGreen" : "text-terracotta"
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                hasEarlyCommit ? "bg-commitGreen" : "bg-terracotta"
              }`}
            />
            {hasEarlyCommit ? `Early Lock @ #${commitWordIndex}` : "Finalized Pick"}
          </span>
        )}
      </div>

      {/* Scrollable Inner Area */}
      <div className="flex-1 min-h-0 overflow-y-auto pt-3.5 pr-1 flex flex-col gap-4">
        <AnimatePresence mode="wait">
          {isRevised && committedProduct && finalProduct ? (
            /* Case A: Revised at finish — Show BOTH cards side by side */
            <motion.div
              key="revised-view"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              className="flex flex-col gap-3"
            >
              <div className="p-3 rounded-xl bg-saffron/10 border border-saffron/30 text-xs text-ink leading-relaxed">
                <span className="font-bold text-terracotta">Note: </span>
                Your final words changed the constraint, so the agent revised its early pick.
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                <div>
                  <span className="block font-mono text-[10px] uppercase text-mutedInk mb-1.5">
                    Earlier Speculative Pick
                  </span>
                  <ProductCard product={committedProduct} isRevised compact />
                </div>
                <div>
                  <span className="block font-mono text-[10px] uppercase text-commitGreen font-bold mb-1.5">
                    Final Revised Pick
                  </span>
                  <ProductCard product={finalProduct} isFinal compact />
                </div>
              </div>
            </motion.div>
          ) : finalProduct ? (
            /* Case B: Final Product Confirmed (with honest early-commit vs end-of-request framing + runner-ups) */
            <motion.div
              key={`final-${finalProduct.product_id}`}
              initial={{ scale: 0.95, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              className="flex flex-col gap-3"
            >
              {hasEarlyCommit ? (
                <div className="px-3 py-2 rounded-xl bg-commitGreen/10 border border-commitGreen/30 text-[11px] font-mono text-commitGreen flex items-center justify-between gap-2">
                  <span>
                    ⚡ Committed early at word {commitWordIndex}/{totalWords}
                  </span>
                  <span className="opacity-80">
                    {searchesUsed} search{searchesUsed === 1 ? "" : "es"}
                  </span>
                </div>
              ) : (
                <div className="px-3 py-2 rounded-xl bg-card border border-hairline text-[11px] font-mono text-mutedInk flex items-center justify-between gap-2">
                  <span>Finalized at word {totalWords} (held until end)</span>
                  <span>
                    {searchesUsed} search{searchesUsed === 1 ? "" : "es"}
                  </span>
                </div>
              )}

              <ProductCard product={finalProduct} isFinal isCommitted={hasEarlyCommit} />

              {runnerUps.length > 0 && (
                <div className="flex flex-col gap-1.5 pt-1">
                  <span className="font-mono text-[10px] uppercase tracking-wider text-mutedInk">
                    Also evaluated before locking #1
                  </span>
                  {runnerUps.map((cand, idx) => (
                    <ProductCard
                      key={cand.product_id}
                      product={cand}
                      rank={idx + 2}
                      variant="row"
                    />
                  ))}
                </div>
              )}
            </motion.div>
          ) : committedProduct ? (
            /* Case C: Mid-Stream Early Committed Product */
            <motion.div
              key={`commit-${committedProduct.product_id}`}
              initial={{ scale: 0.92, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ type: "spring", stiffness: 350, damping: 25 }}
              className="flex flex-col gap-3"
            >
              <div className="px-3 py-2 rounded-xl bg-commitGreen/10 border border-commitGreen/30 text-[11px] font-mono text-commitGreen">
                ⚡ Early commit @ word {commitWordIndex} — still listening for any late changes
              </div>
              <ProductCard product={committedProduct} isCommitted />
            </motion.div>
          ) : topCandidates.length > 0 ? (
            /* Case D: Live candidates gathering as you type or stream */
            <div className="flex flex-col gap-2.5">
              <div className="flex items-center justify-between text-xs text-mutedInk italic shrink-0 pb-1">
                <span className="font-serif">Narrowing Candidates ({topCandidates.length})</span>
                <span className="font-mono text-[10px] text-terracotta font-semibold">Live Filtering</span>
              </div>
              <div className="flex flex-col gap-2">
                {topCandidates.slice(0, 5).map((cand, idx) => (
                  <ProductCard
                    key={cand.product_id}
                    product={cand}
                    rank={idx + 1}
                    variant="row"
                  />
                ))}
              </div>
            </div>
          ) : isStreaming ? (
            /* Case E: Extracting initial constraints */
            <div className="flex flex-col gap-2.5">
              <div className="flex items-center justify-between text-xs text-mutedInk italic shrink-0 pb-1">
                <span className="font-serif">Gathering initial constraints...</span>
                <span className="font-mono text-[10px] text-terracotta font-semibold">Waiting</span>
              </div>
              <div className="flex flex-col gap-2">
                <ProductCardSkeleton variant="row" />
                <ProductCardSkeleton variant="row" />
                <ProductCardSkeleton variant="row" />
              </div>
            </div>
          ) : (
            /* Case F: Idle / Empty State */
            <div className="h-full min-h-[200px] flex flex-col items-center justify-center p-6 text-center text-mutedInk border border-dashed border-hairline rounded-2xl bg-card/40 my-auto">
              <div className="w-12 h-12 rounded-full border border-hairline bg-paper flex items-center justify-center mb-3 text-mutedInk">
                🛍️
              </div>
              <h4 className="font-serif italic text-lg text-ink mb-1">
                No pick yet
              </h4>
              <p className="text-xs text-mutedInk max-w-xs leading-relaxed font-sans">
                As constraints arrive, the agent narrows candidates, locks early when unique, and logs every step below.
              </p>
            </div>
          )}
        </AnimatePresence>

        {/* How It Picked & Finalized — Live Step-by-Step Decision Journey */}
        {timeline.length > 0 && (
          <div className="flex flex-col gap-2 pt-3 border-t border-hairline">
            <div className="flex items-center justify-between">
              <span className="font-mono text-[10px] uppercase tracking-wider text-mutedInk">
                How It Picked &amp; Finalized
              </span>
              <span className="font-mono text-[10px] text-mutedInk">
                {timeline.length} step{timeline.length === 1 ? "" : "s"}
              </span>
            </div>
            <ol className="relative border-l border-hairline ml-2 pl-3.5 flex flex-col gap-2">
              {timeline.map((evt) => {
                const dotColor =
                  evt.type === "commit"
                    ? "bg-commitGreen"
                    : evt.type === "correction"
                      ? "bg-warningRose"
                      : evt.type === "search"
                        ? "bg-terracotta"
                        : evt.type === "finish"
                          ? "bg-ink"
                          : "bg-mutedInk/60";
                const textHighlight =
                  evt.type === "commit"
                    ? "text-commitGreen font-semibold"
                    : evt.type === "correction"
                      ? "text-warningRose"
                      : evt.type === "search"
                        ? "text-terracotta font-medium"
                        : "text-ink";
                return (
                  <li key={evt.id} className="relative text-[11px] leading-snug">
                    <span
                      className={`absolute -left-[19px] top-1 w-2 h-2 rounded-full ${dotColor}`}
                    />
                    <span className="font-mono text-[10px] text-mutedInk mr-1.5">
                      w{evt.word_index}
                    </span>
                    <span className={textHighlight}>{evt.description}</span>
                  </li>
                );
              })}
            </ol>
          </div>
        )}
      </div>
    </div>
  );
}
