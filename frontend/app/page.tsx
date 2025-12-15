"use client";

import { useState } from "react";
import InputUrl from "@/components/InputUrl";
import YouTubePreview from "@/components/YouTubePreview";
import HighlightCard from "@/components/HighlightCard";
import Loader from "@/components/Loader";
import ProgressBar from "@/components/ProgressBar";
import VideoResult from "@/components/VideoResult";
import { processVideo } from "@/lib/api";

export default function Home() {
  const [url, setUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const [moments, setMoments] = useState<any[]>([]);
  const [progress, setProgress] = useState({ percent: 0, step: "" });
  const [videoPath, setVideoPath] = useState("");
  const [output, setOutput] = useState<any>(null);
  const [outputFolder, setOutputFolder] = useState("");

  const listenProgress = (jobId: string) => {
    const evtSource = new EventSource(
      `http://localhost:8000/progress/${jobId}`
    );

    evtSource.onmessage = (e) => {
      const data = JSON.parse(e.data);
      setProgress(data);

      if (data.result) {
        setMoments(data.result.moments);
        setVideoPath(data.result.video_clips)
        setOutputFolder(data.result.output_folder)
        setOutput(data.result)
        evtSource.close();
      }

      if (data.percent >= 100) {
        evtSource.close();
      }
    };
  };

  const handleSubmit = async () => {
    setLoading(true);
    setMoments([]);
    setOutput(null);
    setProgress({ percent: 0, step: "Starting..." });

    try {
      /*const res = await fetch("http://localhost:8000/process", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });

      const data = await res.json();*/
      const data = await processVideo(url);

      if (data.error) {
        alert(data.error);
        setLoading(false);
        return;
      }

      setOutput(data);
      //setMoments(data.moments);
      listenProgress(data.job_id);
    } catch (err) {
      console.error(err);
      alert("Failed to fetch from backend");
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="p-6 max-w-7xl mx-auto">
      <div className="flex flex-col mb-6 space-y-4">
        <InputUrl
          url={url}
          setUrl={setUrl}
          onSubmit={handleSubmit}
          loading={loading}
        />

        <h1 className="font-bold mt-8">🎞️ Original video</h1>
        <YouTubePreview url={url} />

        <h1 className="font-bold mt-8">⏱️ Progression</h1>
        <ProgressBar {...progress} />

        {output && (
            <>
              <h1 className="font-bold mt-8">
                🎯 Final video of the generated clips
              </h1>
              <div className="w-full ">
                <VideoResult videoPath={videoPath} />
              </div>
              <div className="flex justify-start ">
                  <a
                    href={`http://localhost:8000/download/${output.video_id}`}
                    download
                    className="inline-flex items-center gap-2 w-full text-center
                 px-5 py-2.5
                 bg-yellow-600 text-white font-medium
                 rounded-lg
                 hover:bg-yellow-500
                 transition
                 shadow
                 no-underline
                 text-lg font-semibold"
                    target="_blank"
                  >
                    📦 Download all clips (ZIP)
                  </a>
              </div>
            </>
          )}

          <h1 className="font-bold mt-8">💡 Highlights</h1>
          <div className="space-y-2 max-h-[70vh] overflow-y-auto">
            {moments.length === 0 && loading && <Loader />}
            {moments.map((m, i) => (
              <HighlightCard key={i} moment={m} index={i} />
            ))}
          </div>
      </div>
    </main>
  );
}
