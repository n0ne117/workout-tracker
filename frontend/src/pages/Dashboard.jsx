import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { LoaderCircle, RefreshCw, Moon, ChevronRight, ChevronLeft, Smile, Meh, Thermometer, TrendingUp } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../hooks/useApi'
import { WORKOUTS_CHANGED, WELLNESS_CHANGED } from '../hooks/useIntervalsSync'
import { formatDistance, formatDurationLong, relativeDay } from '../utils/format'
import { meta, formatValue, rollingMean, compareToUsual, parseDay, addDays } from '../utils/wellness'
import SportIcon from '../components/SportIcon'
import { Verdict } from '../components/health/Verdict'
import InfoTip from '../components/runlab/InfoTip'

const WELLNESS_DAYS = 60
const longDate = iso => parseDay(iso).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' })
const shortDate = iso => parseDay(iso).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })

const daysBetween = (a, b) => Math.round((parseDay(b) - parseDay(a)) / 86_400_000)

/**
 * The home page: recovery this morning, last night's sleep, this week's
 * training. `?date=YYYY-MM-DD` shows the same for an earlier day.
 */
export default function Dashboard() {
  const [params, setParams] = useSearchParams()
  const date = /^\d{4}-\d{2}-\d{2}$/.test(params.get('date') ?? '') ? params.get('date') : null
  const [dash, setDash] = useState(null)
  const [wellness, setWellness] = useState(null)
  const [error, setError] = useState(null)
  const [refreshing, setRefreshing] = useState(false)

  const load = useCallback(async () => {
    try {
      const d = await api.get(`/dashboard${date ? `?date=${date}` : ''}`)
      // Enough wellness behind the shown day for its "usual".
      const w = await api.get(`/wellness?days=${WELLNESS_DAYS + daysBetween(d.date, d.today)}`)
      setDash(d)
      setWellness(w)
      setError(null)
    } catch (e) {
      setError(e.message)
    }
  }, [date])

  /** Show another day; today is the plain address. */
  const showDay = useCallback(iso => {
    setParams(iso && dash && iso < dash.today ? { date: iso } : {})
  }, [setParams, dash])

  useEffect(() => { load() }, [load])

  // The header's Sync brings new workouts and wellness; show them.
  useEffect(() => {
    window.addEventListener(WORKOUTS_CHANGED, load)
    window.addEventListener(WELLNESS_CHANGED, load)
    return () => {
      window.removeEventListener(WORKOUTS_CHANGED, load)
      window.removeEventListener(WELLNESS_CHANGED, load)
    }
  }, [load])

  async function refresh() {
    setRefreshing(true)
    try {
      await api.post('/wellness/sync', { days_back: 3 })
    } catch { /* not connected, or offline: just reload what is here */ }
    await load()
    setRefreshing(false)
  }

  async function setStatus(status) {
    if (status === dash.status) await api.delete(`/day-status/${dash.date}`)
    else await api.put(`/day-status/${dash.date}`, { status })
    await load()
  }

  // Everything as of the shown day — nothing from after it.
  const series = useMemo(() => {
    if (!wellness || !dash) return {}
    const upTo = wellness.days.filter(x => x.date <= dash.date)
    return Object.fromEntries(wellness.fields.map(f => [f, rollingMean(upTo, f)]))
  }, [wellness, dash])

  if (error && !dash) return <div className="card p-6 text-sm text-red-600 dark:text-red-400">Could not load the dashboard: {error}</div>
  if (!dash) return <div className="card p-10 flex justify-center"><LoaderCircle className="animate-spin text-gray-400" /></div>

  const isToday = dash.date === dash.today
  const stale = dash.wellness_date && dash.wellness_date < dash.date

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-1">
            <button onClick={() => showDay(addDays(dash.date, -1))} className="btn-ghost p-1.5" aria-label="Previous day">
              <ChevronLeft size={20} />
            </button>
            <h1 className="text-2xl font-bold text-gray-900 dark:text-white">{longDate(dash.date)}</h1>
            <button onClick={() => showDay(addDays(dash.date, 1))} disabled={isToday} className="btn-ghost p-1.5" aria-label="Next day">
              <ChevronRight size={20} />
            </button>
            {!isToday && <button onClick={() => showDay(null)} className="btn-secondary text-xs px-2.5 py-1 ml-1">Today</button>}
          </div>
          {stale && (
            <p className="text-sm text-gray-500 dark:text-gray-400">
              {isToday
                ? `Latest health data is from ${shortDate(dash.wellness_date)} — today's arrives once your watch has synced.`
                : `No health data for this day; showing ${shortDate(dash.wellness_date)}.`}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <DayStatus status={dash.status} onChange={setStatus} />
          {isToday && (
            <button onClick={refresh} disabled={refreshing} className="btn-secondary text-xs px-3 py-1.5"
                    title="Fetch the last few days of health data from Intervals.icu">
              <RefreshCw size={14} className={refreshing ? 'animate-spin' : ''} /> Refresh
            </button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <RecoveryCard dash={dash} onPickDay={showDay} className="lg:col-span-2" />
        <SleepCard series={series} day={dash.date} isToday={isToday} />
      </div>

      <Glance series={series} day={dash.date} isToday={isToday} />

      <TrainingCard dash={dash} />
    </div>
  )
}

// ── How you feel ──────────────────────────────────────────────────────────────

const STATUSES = [
  { key: 'fit',    label: 'Fit',    icon: Smile,       on: 'bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-300' },
  { key: 'normal', label: 'Normal', icon: Meh,         on: 'bg-gray-200 text-gray-800 dark:bg-gray-700 dark:text-gray-100' },
  { key: 'sick',   label: 'Sick',   icon: Thermometer, on: 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300' },
]

/** One tap per day; tapping the chosen one again clears it. */
function DayStatus({ status, onChange }) {
  return (
    <div className="inline-flex rounded-lg bg-gray-100 dark:bg-gray-800 p-0.5" role="group" aria-label="How did you feel this day?">
      {STATUSES.map(s => {
        const Icon = s.icon
        return (
          <button key={s.key} onClick={() => onChange(s.key)} aria-pressed={status === s.key}
                  title={s.key === 'sick' ? 'Sick days stay out of your baselines' : `Mark this day ${s.label.toLowerCase()}`}
                  className={clsx('inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium transition-colors',
                    status === s.key ? s.on : 'text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-200')}>
            <Icon size={13} /> {s.label}
          </button>
        )
      })}
    </div>
  )
}

// ── Recovery ──────────────────────────────────────────────────────────────────

const BAND = {
  high:  { ring: 'stroke-green-500', text: 'text-green-600 dark:text-green-400', bar: 'bg-green-500' },
  good:  { ring: 'stroke-green-500', text: 'text-green-600 dark:text-green-400', bar: 'bg-green-500' },
  usual: { ring: 'stroke-brand-500', text: 'text-brand-600 dark:text-brand-400', bar: 'bg-brand-500' },
  low:   { ring: 'stroke-amber-500', text: 'text-amber-600 dark:text-amber-400', bar: 'bg-amber-500' },
  poor:  { ring: 'stroke-red-500',   text: 'text-red-600 dark:text-red-400',     bar: 'bg-red-500' },
}
const bandOf = score => (score >= 70 ? 'high' : score >= 55 ? 'good' : score >= 45 ? 'usual' : score >= 30 ? 'low' : 'poor')

const RECOVERY_INFO =
  'Calculated each morning from your HRV (40 %), resting HR (25 %), sleep (25 %) and yesterday\'s training (10 %), ' +
  'each compared with your own previous four weeks. 50 is an ordinary day for you; higher means better recovered. ' +
  'Not Garmin\'s Body Battery — one value per morning from daily data.'

function hours(secs) {
  if (secs == null) return '—'
  const h = Math.floor(secs / 3600), m = Math.round((secs % 3600) / 60)
  return `${h}h ${String(m).padStart(2, '0')}m`
}

function componentDetail(c) {
  const usual = c.usual
  switch (c.key) {
    case 'hrv': return `${Math.round(c.value)} ms · usual ${Math.round(usual)}`
    case 'restingHR': return `${Math.round(c.value)} bpm · usual ${Math.round(usual)}`
    case 'sleep': return `${hours(c.value)}${c.sleep_score != null ? ` · score ${Math.round(c.sleep_score)}` : ''}${usual ? ` · usual ${hours(usual)}` : ''}`
    case 'strain': return c.value > 0 ? `Load ${Math.round(c.value)} yesterday · usual ${Math.round(usual)}/day` : 'Rest day yesterday'
    default: return ''
  }
}

function Ring({ score, band }) {
  const r = 52, c = 2 * Math.PI * r
  return (
    <svg width="128" height="128" viewBox="0 0 128 128" className="shrink-0" role="img" aria-label={`Recovery ${score} of 100`}>
      <circle cx="64" cy="64" r={r} fill="none" strokeWidth="10" className="stroke-gray-100 dark:stroke-gray-800" />
      <circle cx="64" cy="64" r={r} fill="none" strokeWidth="10" strokeLinecap="round"
              className={BAND[band].ring} strokeDasharray={`${(score / 100) * c} ${c}`} transform="rotate(-90 64 64)" />
      <text x="64" y="64" textAnchor="middle" dominantBaseline="central" className="fill-gray-900 dark:fill-white text-[32px] font-bold">
        {score}
      </text>
    </svg>
  )
}

function RecoveryCard({ dash, onPickDay, className }) {
  const rec = dash.recovery
  return (
    <div className={clsx('card p-5 space-y-4', className)}>
      <div className="flex items-start justify-between gap-2">
        <h2 className="font-semibold text-gray-900 dark:text-white">Recovery</h2>
        <div className="flex items-center gap-3">
          <Link to="/recovery" className="text-xs text-brand-600 dark:text-brand-400 hover:underline inline-flex items-center gap-1">
            <TrendingUp size={13} /> Over time
          </Link>
          <InfoTip text={RECOVERY_INFO} />
        </div>
      </div>

      {!rec ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">
          Not enough data for a recovery score yet. It needs about a week of HRV, resting HR or sleep from Intervals.icu.
        </p>
      ) : <>
        <div className="flex flex-col sm:flex-row sm:items-center gap-5">
          <div className="flex items-center gap-4">
            <Ring score={rec.score} band={rec.band} />
            <div>
              <p className={clsx('text-lg font-semibold', BAND[rec.band].text)}>{rec.label}</p>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                {rec.date === dash.today ? 'This morning' : shortDate(rec.date)} · 50 is an ordinary day for you
              </p>
              {dash.status === 'sick' && (
                <p className="text-xs text-red-600 dark:text-red-400 mt-0.5">Marked sick — left out of your baselines</p>
              )}
              <ScoreHistory history={dash.recovery_history} day={dash.date} onPick={onPickDay} />
            </div>
          </div>
          <ul className="flex-1 space-y-2 min-w-0">
            {rec.components.map(c => (
              <li key={c.key} className="grid grid-cols-[1fr_auto] gap-x-3 items-center">
                <div className="min-w-0">
                  <p className="text-sm text-gray-900 dark:text-white">{c.label}</p>
                  <p className="text-[11px] text-gray-500 dark:text-gray-400 truncate">{componentDetail(c)}</p>
                </div>
                <Points points={c.points} />
              </li>
            ))}
          </ul>
        </div>
        {dash.form && (
          <p className="text-xs text-gray-500 dark:text-gray-400 border-t border-gray-100 dark:border-gray-800 pt-3">
            Fitness {dash.form.ctl} · Fatigue {dash.form.atl} · Form <span className="font-medium text-gray-700 dark:text-gray-300">
              {dash.form.tsb > 0 ? '+' : ''}{dash.form.tsb}</span>
            <span className="text-gray-400"> — form above 0 means fresher than your recent training</span>
          </p>
        )}
      </>}
    </div>
  )
}

/** What one part added to or took from the score, as a bar around zero. */
function Points({ points }) {
  const width = `${Math.min(1, Math.abs(points) / 20) * 50}%`
  return (
    <div className="flex items-center gap-2">
      <div className="relative h-2 w-20 rounded-full bg-gray-100 dark:bg-gray-800">
        <div className="absolute left-1/2 -top-0.5 -bottom-0.5 w-px bg-gray-300 dark:bg-gray-600" />
        <div className={clsx('absolute top-0 bottom-0', points >= 0 ? 'bg-green-500 rounded-r-full' : 'bg-red-500 rounded-l-full')}
             style={points >= 0 ? { left: '50%', width } : { right: '50%', width }} />
      </div>
      <span className="w-9 text-right text-xs tabular-nums text-gray-700 dark:text-gray-300">
        {Math.round(points) > 0 ? '+' : Math.round(points) < 0 ? '−' : '±'}{Math.abs(Math.round(points))}
      </span>
    </div>
  )
}

const STATUS_DOT = { fit: 'bg-green-500', normal: 'bg-gray-400', sick: 'bg-red-500' }

/** The 14 days up to the shown one; a dot under a bar is that day's marker. Tap a day to show it. */
function ScoreHistory({ history, day, onPick }) {
  return (
    <div className="mt-2">
      <div className="flex items-end gap-0.5 h-8" aria-label="Recovery over the last two weeks">
        {history.map(h => (
          <button key={h.date} onClick={() => onPick(h.date)} title={`${shortDate(h.date)}: ${h.score ?? 'no score'}${h.status ? ` · ${h.status}` : ''}`}
                  className="h-full flex flex-col justify-end items-center gap-0.5 w-2">
            <span className={clsx('w-2 rounded-sm', h.score == null ? 'bg-gray-100 dark:bg-gray-800' : BAND[bandOf(h.score)].bar,
                    h.date !== day && 'opacity-60')}
                  style={{ height: `${h.score == null ? 8 : Math.max(8, h.score)}%` }} />
          </button>
        ))}
      </div>
      <div className="flex gap-0.5 h-1.5 mt-0.5">
        {history.map(h => <span key={h.date} className={clsx('w-2 h-1.5 rounded-full', h.status ? STATUS_DOT[h.status] : 'bg-transparent')} />)}
      </div>
      <p className="text-[10px] text-gray-400 mt-0.5">last 14 days · tap a day to show it</p>
    </div>
  )
}

// ── Sleep ─────────────────────────────────────────────────────────────────────

const QUALITY = { 1: 'Great', 2: 'Good', 3: 'Average', 4: 'Poor' }

function SleepCard({ series, day, isToday }) {
  const sleep = series.sleepSecs ?? []
  const last = sleep[sleep.length - 1]
  const at = date => p => p.date === date
  const score = last && series.sleepScore?.find(at(last.date))
  const quality = last && series.sleepQuality?.find(at(last.date))
  const cmp = last ? compareToUsual(sleep, 'sleepSecs', { recent: 1 }) : null
  const nights = sleep.slice(-7)
  const top = Math.max(9 * 3600, ...nights.map(n => n.value))

  return (
    <Link to="/health/sleepSecs" className="card p-5 space-y-3 group hover:border-brand-300 dark:hover:border-brand-700 transition-colors">
      <div className="flex items-start justify-between gap-2">
        <h2 className="font-semibold text-gray-900 dark:text-white flex items-center gap-1.5"><Moon size={16} className="text-brand-500" /> Sleep</h2>
        <ChevronRight size={15} className="text-gray-300 group-hover:text-brand-500 dark:text-gray-600" />
      </div>
      {!last ? (
        <p className="text-sm text-gray-500 dark:text-gray-400">No sleep data yet.</p>
      ) : <>
        <div>
          <p className="text-3xl font-bold text-gray-900 dark:text-white">{hours(last.value)}</p>
          <p className="text-xs text-gray-500 dark:text-gray-400">
            {last.date === day && isToday ? 'Last night' : `Night to ${shortDate(last.date)}`}
            {score && ` · score ${Math.round(score.value)}`}
            {quality && ` · ${QUALITY[quality.value] ?? quality.value}`}
          </p>
        </div>
        {/* Duration only, said plainly: a red "worse" beside a great sleep score read as a contradiction. */}
        {cmp && (
          <p className="text-xs text-gray-600 dark:text-gray-300">
            {Math.abs(cmp.delta) < 600 ? 'About your usual length' :
              `${formatDurationLong(Math.abs(cmp.delta))} ${cmp.delta > 0 ? 'longer' : 'shorter'} than usual`}
            <span className="text-gray-400"> · usual {hours(cmp.usual)}</span>
          </p>
        )}
        <div>
          <div className="relative flex items-end gap-1.5 h-20">
            {cmp && <div className="absolute left-0 right-0 h-px bg-gray-300 dark:bg-gray-600" style={{ bottom: `${(cmp.usual / top) * 100}%` }} title="your usual" />}
            {nights.map((n, i) => (
              <div key={n.date} className="flex-1 flex flex-col items-center gap-1 h-full justify-end" title={`${shortDate(n.date)}: ${hours(n.value)}`}>
                <div className={clsx('w-full rounded-t', i === nights.length - 1 ? 'bg-brand-600 dark:bg-brand-500' : 'bg-brand-500/40')}
                     style={{ height: `${(n.value / top) * 100}%` }} />
              </div>
            ))}
          </div>
          <div className="flex gap-1.5 mt-1">
            {nights.map(n => <span key={n.date} className="flex-1 text-center text-[10px] text-gray-400">{parseDay(n.date).toLocaleDateString(undefined, { weekday: 'narrow' })}</span>)}
          </div>
          <p className="text-[10px] text-gray-400 mt-1">last 7 nights · line: your usual</p>
        </div>
      </>}
    </Link>
  )
}

// ── At a glance ───────────────────────────────────────────────────────────────

const GLANCE = [
  { field: 'restingHR' },
  { field: 'hrv' },
  { field: 'weight', recent: 7, note: '7-day average' },
  { field: 'steps', completeDay: true },
]

function Glance({ series, day, isToday }) {
  const tiles = GLANCE.map(g => {
    let s = series[g.field]
    if (!s?.length) return null
    // Today's steps are still counting in the morning: show the last full day.
    if (g.completeDay && isToday) s = s.filter(p => p.date < day)
    if (!s.length) return null
    const last = s[s.length - 1]
    const cmp = compareToUsual(s, g.field, { recent: g.recent ?? 1 })
    return { ...g, last, cmp, value: g.recent ? cmp?.current ?? last.mean : last.value }
  }).filter(Boolean)
  if (!tiles.length) return null

  return (
    <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
      {tiles.map(t => (
        <Link key={t.field} to={`/health/${t.field}`}
              className="card p-4 flex flex-col group hover:border-brand-300 dark:hover:border-brand-700 transition-colors">
          <div className="flex items-start justify-between gap-2">
            <p className="text-xs font-semibold text-gray-400 dark:text-gray-500 uppercase tracking-wide">{meta(t.field).label}</p>
            <ChevronRight size={15} className="text-gray-300 group-hover:text-brand-500 dark:text-gray-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-gray-900 dark:text-white leading-none">
            {formatValue(t.field, t.value, { unit: false, average: !!t.recent })}
            {meta(t.field).unit && <span className="ml-1 text-sm font-medium text-gray-400">{meta(t.field).unit}</span>}
          </p>
          <p className="mt-1.5 text-[11px] text-gray-400 dark:text-gray-500">
            {t.note ?? relativeDay(t.last.date)}{t.cmp && <> · usual {formatValue(t.field, t.cmp.usual, { average: true })}</>}
          </p>
          <div className="mt-auto pt-2.5">{t.cmp && <Verdict verdict={t.cmp.verdict} />}</div>
        </Link>
      ))}
    </div>
  )
}

// ── Training ──────────────────────────────────────────────────────────────────

function TrainingCard({ dash }) {
  const { this_week: now, last_week: before, workouts, date: today } = dash
  const current = dash.today >= now.start && dash.today <= now.end
  const totals = [
    { label: 'Sessions', now: now.count, before: before.count, fmt: v => v },
    { label: 'Time', now: now.seconds, before: before.seconds, fmt: formatDurationLong },
    { label: 'Distance', now: now.distance_km * 1000, before: before.distance_km * 1000, fmt: v => formatDistance(v, { compact: true }) },
    { label: 'Load', now: now.load, before: before.load, fmt: v => Math.round(v) },
  ]
  const top = Math.max(30, ...now.days.map(d => d.minutes), ...before.days.map(d => d.minutes))

  return (
    <div className="card p-5 space-y-5">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-semibold text-gray-900 dark:text-white">
          Training — {current ? 'this week vs last' : `week of ${shortDate(now.start)} vs the week before`}
        </h2>
        <Link to="/workouts" className="text-xs text-brand-600 dark:text-brand-400 hover:underline">All workouts</Link>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {totals.map(t => (
          <div key={t.label} className="rounded-lg bg-gray-50 dark:bg-gray-800/60 px-3 py-2.5">
            <p className="text-[11px] font-semibold text-gray-400 dark:text-gray-500 uppercase tracking-wide">{t.label}</p>
            <p className="text-lg font-bold text-gray-900 dark:text-white">{t.now ? t.fmt(t.now) : '—'}</p>
            <p className="text-[11px] text-gray-500 dark:text-gray-400">{current ? 'last week' : 'week before'} {t.before ? t.fmt(t.before) : '—'}</p>
          </div>
        ))}
      </div>

      {/* Mon–Sun, minutes trained: last week behind, this week in front. */}
      <div>
        <div className="grid grid-cols-7 gap-2 h-28 items-end">
          {now.days.map((d, i) => {
            const prev = before.days[i]
            const future = d.date > today
            return (
              <div key={d.date} className="h-full flex items-end justify-center gap-0.5"
                   title={`${shortDate(d.date)}: ${d.minutes} min (last week ${prev.minutes} min)`}>
                <div className="w-1/3 rounded-t bg-gray-300 dark:bg-gray-600" style={{ height: `${(prev.minutes / top) * 100}%` }} />
                <div className={clsx('w-1/3 rounded-t', future ? 'bg-transparent' : 'bg-brand-600 dark:bg-brand-500')}
                     style={{ height: `${(d.minutes / top) * 100}%` }} />
              </div>
            )
          })}
        </div>
        <div className="grid grid-cols-7 gap-2 mt-1">
          {now.days.map(d => (
            <span key={d.date} className={clsx('text-center text-[11px]',
              d.date === today ? 'font-semibold text-gray-900 dark:text-white' : 'text-gray-400')}>
              {parseDay(d.date).toLocaleDateString(undefined, { weekday: 'short' })}
            </span>
          ))}
        </div>
        <p className="text-[11px] text-gray-500 dark:text-gray-400 mt-1.5 flex items-center gap-3">
          <span className="inline-flex items-center gap-1"><span className="w-2.5 h-2.5 rounded-sm bg-brand-600 dark:bg-brand-500" /> {current ? 'this week' : 'that week'}</span>
          <span className="inline-flex items-center gap-1"><span className="w-2.5 h-2.5 rounded-sm bg-gray-300 dark:bg-gray-600" /> {current ? 'last week' : 'the week before'}</span>
          <span>· minutes per day</span>
        </p>
      </div>

      <div>
        <p className="text-xs font-semibold text-gray-400 dark:text-gray-500 uppercase tracking-wide mb-1">{current ? 'This week' : 'That week'}</p>
        {workouts.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">{current ? 'No workouts yet this week.' : 'No workouts that week.'}</p>
        ) : (
          <ul className="divide-y divide-gray-100 dark:divide-gray-800">
            {workouts.map(w => (
              <li key={w.id}>
                <Link to={`/workouts/${w.id}`} className="flex items-center gap-3 py-2 hover:bg-gray-50 dark:hover:bg-gray-800/50 -mx-2 px-2 rounded-lg">
                  <SportIcon sport={w.sport} size={28} />
                  <div className="flex-1 min-w-0">
                    <p className="text-sm text-gray-900 dark:text-white truncate">{w.title}</p>
                    <p className="text-[11px] text-gray-500 dark:text-gray-400">{relativeDay(w.started_at)}</p>
                  </div>
                  <div className="text-right text-xs tabular-nums text-gray-700 dark:text-gray-300 whitespace-nowrap">
                    <p>{formatDurationLong(w.moving_time_seconds)}{w.distance_meters ? ` · ${formatDistance(w.distance_meters, { compact: true })}` : ''}</p>
                    {w.load != null && <p className="text-[11px] text-gray-400">load {Math.round(w.load)}</p>}
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
