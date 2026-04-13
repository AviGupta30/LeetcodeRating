import { useState, useEffect } from 'react'
import {
  TrendingUp,
  TrendingDown,
  Minus,
  Loader2,
  AlertCircle,
  ChevronRight,
  Activity,
  User,
  Trophy,
  Sparkles,
} from 'lucide-react'

const API_BASE = 'http://127.0.0.1:9000'

/* ─── Input field ─────────────────────────────────────────────────────── */
function InputField({ id, label, icon: Icon, value, onChange, placeholder, hint }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label
        htmlFor={id}
        className="text-xs font-semibold uppercase tracking-widest text-slate-400"
      >
        {label}
      </label>
      <div className="relative group">
        <Icon
          size={16}
          className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500
                     group-focus-within:text-indigo-400 transition-colors duration-200"
        />
        <input
          id={id}
          type="text"
          value={value}
          onChange={onChange}
          placeholder={placeholder}
          autoComplete="off"
          spellCheck="false"
          className="w-full pl-10 pr-4 py-3.5 rounded-xl
                     bg-slate-800/60 border border-slate-700/60
                     text-slate-100 placeholder-slate-600 text-sm
                     focus:outline-none focus:border-indigo-500/70 focus:ring-2 focus:ring-indigo-500/20
                     transition-all duration-200"
        />
      </div>
      {hint && (
        <p className="text-[11px] text-slate-600 pl-1 leading-relaxed">{hint}</p>
      )}
    </div>
  )
}

/* ─── Select field ────────────────────────────────────────────────────── */
function SelectField({ id, label, icon: Icon, value, onChange, options, hint }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label
        htmlFor={id}
        className="text-xs font-semibold uppercase tracking-widest text-slate-400"
      >
        {label}
      </label>
      <div className="relative group">
        <Icon
          size={16}
          className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-500
                     group-focus-within:text-indigo-400 transition-colors duration-200 z-10"
        />
        <select
          id={id}
          value={value}
          onChange={onChange}
          className="w-full pl-10 pr-8 py-3.5 rounded-xl appearance-none
                     bg-slate-800/60 border border-slate-700/60
                     text-slate-100 text-sm cursor-pointer
                     focus:outline-none focus:border-indigo-500/70 focus:ring-2 focus:ring-indigo-500/20
                     transition-all duration-200"
        >
          {options.length === 0 ? (
            <option value="" disabled>Loading contests...</option>
          ) : (
            options.map((opt) => (
              <option key={opt} value={opt} className="bg-slate-800 text-slate-100 py-1 font-mono">
                {opt}
              </option>
            ))
          )}
        </select>
        {/* Custom arrow mimicking native select styling */}
        <div className="absolute right-4 top-1/2 -translate-y-1/2 pointer-events-none text-slate-500">
          <ChevronRight size={14} className="rotate-90 opacity-70" />
        </div>
      </div>
      {hint && (
        <p className="text-[11px] text-slate-600 pl-1 leading-relaxed">{hint}</p>
      )}
    </div>
  )
}

/* ─── Delta pill ──────────────────────────────────────────────────────── */
function DeltaPill({ delta }) {
  if (delta === 0)
    return (
      <span className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full
                       bg-slate-700/60 text-slate-400 text-sm font-bold">
        <Minus size={13} /> 0.00
      </span>
    )
  if (delta > 0)
    return (
      <span className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full
                       bg-emerald-500/15 border border-emerald-500/25 text-emerald-400 text-sm font-bold">
        <TrendingUp size={13} /> +{delta.toFixed(2)}
      </span>
    )
  return (
    <span className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full
                     bg-red-500/15 border border-red-500/25 text-red-400 text-sm font-bold">
      <TrendingDown size={13} /> {delta.toFixed(2)}
    </span>
  )
}

/* ─── Stat tile ───────────────────────────────────────────────────────── */
function StatTile({ label, value, accent = false }) {
  return (
    <div
      className={`flex flex-col gap-1 rounded-xl p-4 border
        ${accent
          ? 'bg-indigo-500/10 border-indigo-500/25'
          : 'bg-slate-800/50 border-slate-700/40'}`}
    >
      <span className="text-[10px] uppercase tracking-widest font-semibold text-slate-500">
        {label}
      </span>
      <span className={`text-xl font-bold ${accent ? 'text-indigo-300' : 'text-slate-200'}`}>
        {value}
      </span>
    </div>
  )
}

/* ─── Main App ────────────────────────────────────────────────────────── */
export default function App() {
  const [form,    setForm]    = useState({ handle: '', contest_id: '' })
  const [contests, setContests] = useState([])
  const [contestsLoading, setContestsLoading] = useState(true)
  const [result,  setResult]  = useState(null)
  const [loading, setLoading] = useState(false)
  const [error,   setError]   = useState(null)

  // 1. Fetch available contests on mount
  useEffect(() => {
    async function fetchContests() {
      setContestsLoading(true)
      try {
        const res = await fetch(`${API_BASE}/contests`)
        const data = await res.json()
        if (Array.isArray(data) && data.length > 0) {
          setContests(data)
          setForm(f => ({ ...f, contest_id: data[0] }))
        }
      } catch (err) {
        console.error('Failed to load contests:', err)
      } finally {
        setContestsLoading(false)
      }
    }
    fetchContests()
  }, [])

  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }))

  // 2. Submit form to predict endpoint
  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!form.handle.trim() || !form.contest_id) return

    setLoading(true)
    setResult(null)
    setError(null)

    try {
      const res = await fetch(`${API_BASE}/predict`, {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({
          handle:     form.handle.trim(),
          contest_id: form.contest_id.trim(),
        }),
      })

      const data = await res.json()

      if (!res.ok) {
        throw new Error(data?.detail ?? `Server error ${res.status}`)
      }

      setResult(data)
    } catch (err) {
      setError(err.message ?? 'Unknown error. Is the backend running?')
    } finally {
      setLoading(false)
    }
  }

  const delta = result ? result.predicted_delta : 0

  return (
    <div
      className="min-h-screen bg-slate-950 text-slate-100
                 flex flex-col items-center justify-center p-4 sm:p-8"
      style={{ fontFamily: "'Inter', 'Segoe UI', system-ui, sans-serif" }}
    >
      {/* ── Ambient glows ── */}
      <div className="fixed inset-0 pointer-events-none overflow-hidden" aria-hidden="true">
        <div className="absolute -top-60 left-1/2 -translate-x-1/2 w-[700px] h-[700px]
                        rounded-full bg-indigo-600/8 blur-[140px]" />
        <div className="absolute bottom-[-120px] right-[-120px] w-[400px] h-[400px]
                        rounded-full bg-violet-600/6 blur-[120px]" />
      </div>

      {/* ── Header ── */}
      <header className="relative z-10 flex flex-col items-center gap-3 mb-10 text-center">
        <div className="flex items-center justify-center w-14 h-14 rounded-2xl
                        bg-indigo-600/20 border border-indigo-500/30
                        shadow-lg shadow-indigo-900/30 mb-1">
          <Activity size={26} className="text-indigo-400" />
        </div>

        <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight
                       bg-gradient-to-r from-slate-100 via-indigo-200 to-violet-300
                       bg-clip-text text-transparent">
          LeetCode Rating Predictor
        </h1>

        <p className="text-slate-500 text-sm max-w-sm leading-relaxed">
          Enter your handle and select a contest. Our reverse-engineered{' '}
          <span className="text-indigo-400 font-medium">f(k)</span> volatility model
          does the rest.
        </p>
      </header>

      {/* ── Card ── */}
      <main className="relative z-10 w-full max-w-md">
        <div className="rounded-2xl border border-slate-700/50 bg-slate-900/80
                        backdrop-blur-xl shadow-2xl shadow-black/50 p-7 sm:p-9">

          {/* Form */}
          <form onSubmit={handleSubmit} className="flex flex-col gap-5" id="predict-form">

            <InputField
              id="handle"
              label="LeetCode Handle"
              icon={User}
              value={form.handle}
              onChange={set('handle')}
              placeholder="e.g. nayan21100"
              hint="Your exact LeetCode username — case sensitive"
            />

            <SelectField
              id="contest_id"
              label={contestsLoading ? 'Contest  (loading from LeetCode…)' : `Contest  (${contests.length} available)`}
              icon={Trophy}
              value={form.contest_id}
              onChange={set('contest_id')}
              options={contestsLoading ? [] : contests}
            />

            <button
              id="predict-btn"
              type="submit"
              disabled={loading || !form.handle.trim() || !form.contest_id || contestsLoading}
              className="mt-1 w-full flex items-center justify-center gap-2
                         py-4 px-6 rounded-xl font-semibold text-sm tracking-wide
                         bg-indigo-600 hover:bg-indigo-500 active:scale-[0.98]
                         transition-all duration-200
                         disabled:opacity-50 disabled:cursor-not-allowed
                         shadow-lg shadow-indigo-900/40"
            >
              {loading ? (
                <>
                  <Loader2 size={15} className="animate-spin" />
                  Fetching prediction…
                </>
              ) : (
                <>
                  <Sparkles size={15} />
                  Predict My Rating
                  <ChevronRight size={15} />
                </>
              )}
            </button>
          </form>

          {/* ── Error alert ── */}
          {error && (
            <div
              id="error-alert"
              className="mt-5 flex items-start gap-3 rounded-xl
                         border border-red-500/30 bg-red-950/40 p-4"
            >
              <AlertCircle size={16} className="mt-0.5 shrink-0 text-red-400" />
              <div className="flex flex-col gap-0.5">
                <span className="text-sm font-semibold text-red-300">Not Found</span>
                <span className="text-xs text-red-400/80 leading-relaxed">{error}</span>
              </div>
            </div>
          )}

          {/* ── Results ── */}
          {result && !error && (
            <div id="results-panel" className="mt-7 flex flex-col gap-4">

              {/* Gradient divider */}
              <div className="flex items-center gap-3">
                <div className="flex-1 h-px bg-gradient-to-r from-transparent via-slate-700 to-transparent" />
                <span className="text-[10px] uppercase tracking-widest text-slate-600 font-semibold">
                  Prediction
                </span>
                <div className="flex-1 h-px bg-gradient-to-r from-transparent via-slate-700 to-transparent" />
              </div>

              {/* Handle + contest badges */}
              <div className="flex flex-wrap items-center justify-center gap-2">
                <span className="px-2.5 py-1 rounded-lg bg-slate-800
                                 border border-slate-700/60 text-slate-300 text-xs font-mono">
                  {result.handle}
                </span>
                <span className="text-slate-600 text-xs">·</span>
                <span className="px-2.5 py-1 rounded-lg bg-slate-800
                                 border border-slate-700/60 text-indigo-400 text-xs font-mono">
                  {result.contest_id}
                </span>
              </div>

              {/* Hero rating */}
              <div className="flex flex-col items-center gap-3 py-8 rounded-2xl
                              bg-gradient-to-br from-indigo-500/10 via-slate-800/40 to-violet-500/10
                              border border-indigo-500/20">
                <span className="text-[10px] uppercase tracking-widest text-slate-500 font-semibold">
                  Predicted New Rating
                </span>
                <span
                  id="new-rating-value"
                  className="text-7xl font-black tracking-tight leading-none
                             bg-gradient-to-br from-indigo-300 via-violet-300 to-purple-400
                             bg-clip-text text-transparent"
                >
                  {result.predicted_new_rating.toFixed(0)}
                </span>
                <DeltaPill delta={delta} />
              </div>

              {/* Stat tiles — 2x2 grid */}
              <div className="grid grid-cols-2 gap-3">
                <StatTile
                  label="Previous Rating"
                  value={result.old_rating.toFixed(2)}
                />
                <StatTile
                  label="Δ Change"
                  value={`${delta >= 0 ? '+' : ''}${delta.toFixed(2)}`}
                  accent
                />
                <StatTile
                  label="Actual Rank"
                  value={`#${result.actual_rank?.toLocaleString() ?? '—'}`}
                />
                <StatTile
                  label="Contests Played"
                  value={result.contest_count ?? '—'}
                />
              </div>
            </div>
          )}
        </div>

        <p className="text-center text-slate-700 text-xs mt-5">
          Powered by the Open Codeforces algorithm ·{' '}
          <span className="text-indigo-800">api:9000</span>
        </p>
      </main>
    </div>
  )
}
