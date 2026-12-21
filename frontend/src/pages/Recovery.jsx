import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { ArrowLeft, LoaderCircle } from 'lucide-react'
import clsx from 'clsx'
import { api } from '../hooks/useApi'
import { rollingMean, monthlyMeans, addDays } from '../utils/wellness'
import { isoDate } from '../utils/format'
import TrendChart from '../components/health/TrendChart'

const RANGES = [
  { key: '90d', label: '90 days', days: 90 },
  { key: '6m',  label: '6 months', days: 182 },
  { key: '1y',  label: '1 year', days: 365 },
  { key: '2y',  label: '2 years', days: 730 },
  { key: 'all', label: 'All', days: null },
]
const RANGE_KEY = 'recovery-range'
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const MARK = { fit: 'fill-green-500', normal: 'fill-gray-400', sick: 'fill-red-500' }
const score = v => (v == null ? '—' : `${Math.round(v)}`)

function loadRange() {
  try { return RANGES.find(r => r.key === localStorage.getItem(RANGE_KEY))?.key ?? '90d' } catch { return '90d' }
}

/** The recovery score and your day markers over time — under the dashboard. */
export default function Recovery() {
  const navigate = useNavigate()
  const [range, setRange] = useState(loadRange)
  const [days, setDays] = useState(null)
  const [error, setError] = useState(null)
  const rangeDays = RANGES.find(r => r.key === range).days

  useEffect(() => {
    setDays(null)
    api.get(`/dashboard/recovery${rangeDays ? `?days=${rangeDays}` : ''}`)
      .then(r => setDays(r.days)).catch(e => setError(e.message))
  }, [rangeDays])

  function pickRange(key) {
    setRange(key)
    try { localStorage.setItem(RANGE_KEY, key) } catch { /* private mode */ }
  }

  const scored = useMemo(() => (days ?? []).filter(d => d.score != null), [days])
  const series = useMemo(() => rollingMean(scored, 'score'), [scored])
  const today = isoDate(new Date())

  const back = (
    <Link to="/" className="inline-flex items-center gap-1.5 text-sm text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-200">
      <ArrowLeft size={15} /> Dashboard
    </Link>
  )
  if (error) return <div className="space-y-4">{back}<div className="card p-6 text-sm text-red-600 dark:text-red-400">{error}</div></div>

  const avg = scored.length ? scored.reduce((a, d) => a + d.score, 0) / scored.length : null
  const count = pred => scored.filter(pred).length
  const marked = status => (days ?? []).filter(d => d.status === status).length
  const from = rangeDays ? addDays(today, -(rangeDays - 1)) : scored[0]?.date
  const months = monthlyMeans(scored.map(d => ({ date: d.date, value: d.score })))
  const sickScored = scored.filter(d => d.status === 'sick')

  return (
    <div className="space-y-6">
      {back}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Recovery over time</h1>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            Your morning score and how you marked each day. Tap the chart to open that day on the dashboard.
          </p>
        </div>
        <div className="inline-flex rounded-lg bg-gray-100 dark:bg-gray-800 p-0.5">
          {RANGES.map(r => (
            <button key={r.key} onClick={() => pickRange(r.key)}
                    className={clsx('px-3 py-1 rounded-md text-xs font-medium transition-colors',
                      range === r.key ? 'bg-white dark:bg-gray-900 text-gray-900 dark:text-white shadow-sm'
                                      : 'text-gray-500 hover:text-gray-800 dark:text-gray-400 dark:hover:text-gray-200')}>
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {!days ? (
        <div className="card p-10 flex justify-center"><LoaderCircle className="animate-spin text-gray-400" /></div>
      ) : scored.length < 2 ? (
        <div className="card p-6 text-sm text-gray-500 dark:text-gray-400">Not enough scored days in this range.</div>
      ) : <>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          {[
            { label: 'Average', value: score(avg), sub: `${scored.length} scored days` },
            { label: 'Well recovered', value: count(d => d.score >= 70), sub: 'days at 70 or more' },
            { label: 'Below usual', value: count(d => d.score < 45), sub: 'days under 45' },
            { label: 'Marked', value: `${marked('fit')} · ${marked('normal')} · ${marked('sick')}`, sub: 'fit · normal · sick days' },
          ].map(t => (
            <div key={t.label} className="card p-4">
              <p className="text-xs font-semibold text-gray-400 dark:text-gray-500 uppercase tracking-wide">{t.label}</p>
              <p className="mt-1.5 text-xl font-bold text-gray-900 dark:text-white">{t.value}</p>
              <p className="mt-1 text-[11px] text-gray-400 dark:text-gray-500">{t.sub}</p>
            </div>
          ))}
        </div>

        <div className="card p-5 space-y-3">
          <h2 className="font-semibold text-gray-900 dark:text-white">Score</h2>
          <p className="text-xs text-gray-500 dark:text-gray-400 flex flex-wrap items-center gap-x-4 gap-y-1">
            <span className="inline-flex items-center gap-1.5"><span className="w-2 h-2 rounded-full bg-brand-500/50" /> each morning</span>
            <span className="inline-flex items-center gap-1.5"><span className="w-4 h-0.5 rounded bg-brand-600 dark:bg-brand-500" /> 7-day average</span>
            <span className="inline-flex items-center gap-1.5"><span className="w-1 h-2.5 rounded-sm bg-green-500" /><span className="w-1 h-2.5 rounded-sm bg-red-500" /> days marked fit / sick</span>
            <span>· 50 is an ordinary day</span>
          </p>
          <TrendChart field="recovery" series={series} domain={[from, today]} height={260}
                      dotRadius={2.25} dotOpacity={0.45} format={score} labels={{ value: 'score' }}
                      marks={(days ?? []).filter(d => d.status && d.status !== 'normal').map(d => ({ date: d.date, className: MARK[d.status] }))}
                      onPick={iso => navigate(iso === today ? '/' : `/?date=${iso}`)} />
        </div>

        {sickScored.length > 0 && (
          <p className="text-sm text-gray-600 dark:text-gray-300">
            On the {sickScored.length} day{sickScored.length === 1 ? '' : 's'} you marked sick your score averaged{' '}
            <strong>{score(sickScored.reduce((a, d) => a + d.score, 0) / sickScored.length)}</strong>
            {avg != null && <> (overall {score(avg)})</>}. Those days are left out of later days' baselines.
          </p>
        )}

        {months.length >= 3 && (
          <div className="card p-5 space-y-3">
            <h2 className="font-semibold text-gray-900 dark:text-white">Monthly average</h2>
            <TrendChart field="recovery" series={months} domain={[months[0].date, months[months.length - 1].date]}
                        height={200} dotRadius={3.5} dotOpacity={0.9} format={score}
                        labels={{ day: iso => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`, value: 'avg', mean: null }} />
          </div>
        )}
      </>}
    </div>
  )
}
