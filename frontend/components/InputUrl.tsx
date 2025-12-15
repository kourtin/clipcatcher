"use client";

export default function InputUrl({
  url,
  setUrl,
  onSubmit,
  loading,
}: any) {
  return (
    <div className="flex gap-3">
      <input
        value={url}
        onChange={(e) => setUrl(e.target.value)}
        placeholder="Paste YouTube URL..."
        className="
        flex-1 p-3 rounded
        bg-slate-900
        border border-slate-700
        text-white text-lg
        "
      />
      <button
        onClick={onSubmit}
        disabled={loading}
        className="text-lg font-bold text-white px-6 py-3 bg-blue-600 rounded hover:bg-blue-500 disabled:opacity-50"
      >
        {loading ? "Processing..." : "Analyze"}
      </button>
    </div>
  );
}
