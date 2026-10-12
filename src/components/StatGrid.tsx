export type Stat = { label: string; value: string | number; alert?: boolean };

// A row of summary numbers. Values always come from the backend; nothing is invented.
export default function StatGrid({ stats, label }: { stats: Stat[]; label: string }) {
  return (
    <section className="stats" aria-label={label}>
      {stats.map((stat) => (
        <div className="stat" key={stat.label}>
          <span className={stat.alert ? "stat-value is-alert" : "stat-value"}>{stat.value}</span>
          <span className="stat-label">{stat.label}</span>
        </div>
      ))}
    </section>
  );
}
