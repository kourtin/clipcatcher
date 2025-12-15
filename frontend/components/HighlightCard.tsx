export default function HighlightCard({ moment, index }: any) {
  return (
    <div className="border border-slate-800 rounded p-4 bg-slate-900">
      <div className="text-lg text-slate-400">
        Clip {index + 1}
      </div>
      <div className="text-xl font-semibold">
        ⏱️ {moment.timestamp}s → {moment.duration}s
      </div>
      <p className="text-xl mt-2 text-slate-300">
        {moment.description}
      </p>
    </div>
  );
}
