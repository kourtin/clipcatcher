export default function VideoResult({ videoPath }: any) {
  const url = `http://localhost:8000${videoPath.replace("\\", "/")}`;

  return (
    <div className="flex flex-col gap-4">
      {/* VIDEO */}
      <div className="w-full aspect-video rounded border border-slate-700 bg-black">
          <video
              src={url}
              controls
              className="w-full rounded h-full object-contain bg-black"
          />
      </div>
      {/* DOWNLOAD BUTTON */}
      <div className="flex justify-start">
          <a
            href={url}
            download
            className="inline-flex items-center gap-2 w-full
                 px-5 py-2.5
                 bg-green-600 text-white font-medium
                 rounded-lg
                 hover:bg-green-500
                 transition
                 shadow
                 no-underline
                 text-lg font-semibold"
            target="_blank"
          >
            ⬇ Download the final video
          </a>
      </div>
    </div>
  );
}
