export default function YouTubePreview({ url }: { url: string }) {
  if (!url) return null;

  const match = url.match(
    /(?:youtube\.com\/.*v=|youtu\.be\/)([^&]+)/,
  );

  if (!match) return null;

  const videoId = match[1];

  return (
    <div className="aspect-video rounded overflow-hidden border border-slate-800">
      <iframe
        src={`https://www.youtube.com/embed/${videoId}`}
        className="w-full h-full"
        allowFullScreen
      />
    </div>
  );
}
