export default function ProgressBar({ percent, step }: any) {
    //if (!progress) return null;
  return (
    <div className="space-y-2">
      <div className="text-lg text-slate-200">{step}</div>
      <div className="w-full bg-slate-800 rounded h-8 overflow-hidden">
        <div
          className="bg-red-600 h-full transition-all"
          style={{ width: `${percent}%` }}
        />
      </div>
      <div className="text-lg text-right text-slate-200">
        {percent}%
      </div>
    </div>
  );
}
