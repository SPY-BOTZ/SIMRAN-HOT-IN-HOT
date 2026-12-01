import React, { useEffect, useRef, useState } from 'react';
import {
  Download,
  Maximize,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  Volume2,
  VolumeX,
  X,
} from 'lucide-react';
import { resolveMediaUrl } from '../lib/api';
import { MovieItem, QualityKey } from '../types/movie';

interface VideoPlayerModalProps {
  movie: MovieItem;
  quality: QualityKey;
  onClose: () => void;
}

const SPEEDS = [0.75, 1.0, 1.25, 1.5, 2.0];

function formatTime(sec: number): string {
  if (!Number.isFinite(sec) || sec < 0) return '0:00';
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (h > 0) {
    return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }
  return `${m}:${String(s).padStart(2, '0')}`;
}

export const VideoPlayerModal: React.FC<VideoPlayerModalProps> = ({
  movie,
  quality,
  onClose,
}) => {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [speed, setSpeed] = useState(1.0);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [streamError, setStreamError] = useState<string | null>(null);

  const variant = movie.variants[quality] || Object.values(movie.variants)[0];
  const streamUrl = resolveMediaUrl(variant?.streamUrl || '');
  const downloadUrl = resolveMediaUrl(variant?.downloadUrl || streamUrl);

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      v.play().catch(() => {});
    } else {
      v.pause();
    }
  };

  const seekBy = (delta: number) => {
    const v = videoRef.current;
    if (!v) return;
    v.currentTime = Math.max(0, Math.min(v.duration || 0, v.currentTime + delta));
  };

  const changeSpeed = (newSpeed: number) => {
    setSpeed(newSpeed);
    if (videoRef.current) {
      videoRef.current.playbackRate = newSpeed;
    }
  };

  const toggleFullscreen = () => {
    const el = containerRef.current;
    if (!el) return;
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    } else {
      el.requestFullscreen?.().catch(() => {});
    }
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      } else if (e.key === ' ') {
        e.preventDefault();
        togglePlay();
      } else if (e.key === 'ArrowRight') {
        seekBy(10);
      } else if (e.key === 'ArrowLeft') {
        seekBy(-10);
      } else if (e.key.toLowerCase() === 'm') {
        setMuted((prev) => {
          const next = !prev;
          if (videoRef.current) videoRef.current.muted = next;
          return next;
        });
      } else if (e.key.toLowerCase() === 'f') {
        toggleFullscreen();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/95 backdrop-blur-md p-3 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label={`Playing ${movie.title}`}
    >
      <div
        ref={containerRef}
        className="w-full max-w-5xl rounded-2xl border border-white/10 bg-[#08090d] overflow-hidden shadow-2xl"
      >
        {/* Player Top Header */}
        <div className="flex items-center justify-between gap-4 border-b border-white/10 px-4 py-3 sm:px-6">
          <div className="min-w-0">
            <h2 className="font-display text-base sm:text-lg font-bold text-white truncate">
              {movie.title}
            </h2>
            <p className="font-mono text-xs text-zinc-400">
              {quality} · {movie.language} · {movie.year}
            </p>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {downloadUrl && (
              <a
                href={downloadUrl}
                download
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-rose-500 transition-colors whitespace-nowrap"
              >
                <Download className="h-3.5 w-3.5" />
                Download
              </a>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close video player"
              className="rounded-lg border border-white/10 bg-white/5 p-2 text-zinc-300 hover:bg-white/15 hover:text-white transition-colors"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Video Viewport */}
        <div className="relative aspect-video w-full bg-black flex items-center justify-center">
          {streamUrl && !streamError ? (
            <video
              ref={videoRef}
              src={streamUrl}
              poster={resolveMediaUrl(movie.backdrop)}
              playsInline
              autoPlay
              muted={muted}
              onPlay={() => setPlaying(true)}
              onPause={() => setPlaying(false)}
              onTimeUpdate={() => setCurrentTime(videoRef.current?.currentTime || 0)}
              onLoadedMetadata={() => setDuration(videoRef.current?.duration || 0)}
              onError={() =>
                setStreamError(
                  'This stream requires the Telegram aiohttp worker or a browser-compatible MP4 container. You can download the file directly below.'
                )
              }
              className="h-full w-full object-contain"
            />
          ) : (
            <div className="flex flex-col items-center justify-center p-6 text-center max-w-md">
              <p className="text-sm text-zinc-300 leading-relaxed">
                {streamError || 'No direct stream link attached for this quality yet.'}
              </p>
              {downloadUrl && (
                <a
                  href={downloadUrl}
                  download
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-4 inline-flex items-center gap-2 rounded-xl bg-rose-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-rose-500 transition-colors"
                >
                  <Download className="h-4 w-4" />
                  Direct Download File
                </a>
              )}
            </div>
          )}
        </div>

        {/* Custom Transport & Speed Controls */}
        <div className="border-t border-white/10 bg-[#0d0e14] px-4 py-3 sm:px-6 space-y-2.5">
          {/* Seek Bar */}
          <div className="flex items-center gap-3">
            <span className="font-mono text-xs text-zinc-400 w-12 text-right">
              {formatTime(currentTime)}
            </span>
            <input
              type="range"
              min={0}
              max={duration || 100}
              value={currentTime}
              onChange={(e) => {
                const val = Number(e.target.value);
                setCurrentTime(val);
                if (videoRef.current) videoRef.current.currentTime = val;
              }}
              aria-label="Seek video timeline"
              className="flex-1 accent-rose-500 cursor-pointer h-1.5"
            />
            <span className="font-mono text-xs text-zinc-400 w-12">
              {formatTime(duration)}
            </span>
          </div>

          {/* Buttons & Playback Speed */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={togglePlay}
                aria-label={playing ? 'Pause' : 'Play'}
                className="flex h-9 w-9 items-center justify-center rounded-lg bg-rose-600 text-white hover:bg-rose-500 transition-colors"
              >
                {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4 ml-0.5" />}
              </button>
              <button
                type="button"
                onClick={() => seekBy(-10)}
                className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/5 px-2.5 py-2 font-mono text-xs text-zinc-200 hover:bg-white/10 transition-colors whitespace-nowrap"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                -10s
              </button>
              <button
                type="button"
                onClick={() => seekBy(10)}
                className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/5 px-2.5 py-2 font-mono text-xs text-zinc-200 hover:bg-white/10 transition-colors whitespace-nowrap"
              >
                <RotateCw className="h-3.5 w-3.5" />
                +10s
              </button>
              <button
                type="button"
                onClick={() => {
                  const next = !muted;
                  setMuted(next);
                  if (videoRef.current) videoRef.current.muted = next;
                }}
                aria-label={muted ? 'Unmute' : 'Mute'}
                className="rounded-lg border border-white/10 bg-white/5 p-2 text-zinc-200 hover:bg-white/10 transition-colors"
              >
                {muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
              </button>
            </div>

            <div className="flex items-center gap-2">
              <div className="flex items-center gap-1 rounded-lg border border-white/10 bg-black/40 p-1">
                {SPEEDS.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => changeSpeed(s)}
                    className={`rounded-md px-2 py-1 font-mono text-[11px] font-semibold transition-colors whitespace-nowrap ${
                      speed === s
                        ? 'bg-rose-600 text-white'
                        : 'text-zinc-400 hover:text-white'
                    }`}
                  >
                    {s}x
                  </button>
                ))}
              </div>
              <button
                type="button"
                onClick={toggleFullscreen}
                aria-label="Toggle fullscreen"
                className="rounded-lg border border-white/10 bg-white/5 p-2 text-zinc-200 hover:bg-white/10 transition-colors"
              >
                <Maximize className="h-4 w-4" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
