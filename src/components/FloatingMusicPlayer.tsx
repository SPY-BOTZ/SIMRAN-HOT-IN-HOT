import React, { useEffect, useRef, useState } from 'react';
import { Music, Pause, Play, SkipBack, SkipForward, Volume2, X } from 'lucide-react';
import { SongTrack } from '../types/movie';

interface FloatingMusicPlayerProps {
  songs: SongTrack[];
}

const SPEED_OPTIONS = [0.75, 1.0, 1.25, 1.5];

export const FloatingMusicPlayer: React.FC<FloatingMusicPlayerProps> = ({ songs }) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [trackIndex, setTrackIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [volume, setVolume] = useState(0.7);
  const [speed, setSpeed] = useState(1.0);

  // Draggable offset from bottom-right anchor
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const dragRef = useRef<{ active: boolean; startX: number; startY: number; origX: number; origY: number }>({
    active: false,
    startX: 0,
    startY: 0,
    origX: 0,
    origY: 0,
  });

  const currentTrack = songs[trackIndex];

  useEffect(() => {
    if (trackIndex >= songs.length && songs.length > 0) {
      setTrackIndex(0);
    }
  }, [songs.length, trackIndex]);

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.volume = volume;
      audioRef.current.playbackRate = speed;
    }
  }, [volume, speed, currentTrack?.url]);

  const togglePlay = () => {
    const audio = audioRef.current;
    if (!audio || !currentTrack) return;
    if (audio.paused) {
      audio.play().catch(() => {});
    } else {
      audio.pause();
    }
  };

  const nextTrack = () => {
    if (songs.length === 0) return;
    setTrackIndex((prev) => (prev + 1) % songs.length);
  };

  const prevTrack = () => {
    if (songs.length === 0) return;
    setTrackIndex((prev) => (prev - 1 + songs.length) % songs.length);
  };

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if ((e.target as HTMLElement).closest('button, input')) return;
    dragRef.current = {
      active: true,
      startX: e.clientX,
      startY: e.clientY,
      origX: offset.x,
      origY: offset.y,
    };
    e.currentTarget.setPointerCapture(e.pointerId);
  };

  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    setOffset({
      x: Math.min(0, Math.max(-window.innerWidth + 100, dragRef.current.origX + dx)),
      y: Math.min(0, Math.max(-window.innerHeight + 100, dragRef.current.origY + dy)),
    });
  };

  const onPointerUp = () => {
    dragRef.current.active = false;
  };

  return (
    <div
      style={{ transform: `translate3d(${offset.x}px, ${offset.y}px, 0)` }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      className="fixed bottom-4 right-4 z-40 select-none touch-none"
    >
      {currentTrack && (
        <audio
          ref={audioRef}
          src={currentTrack.url}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={nextTrack}
        />
      )}

      {!expanded ? (
        <button
          type="button"
          onClick={() => setExpanded(true)}
          aria-label="Open mini music player"
          className="flex h-12 w-12 items-center justify-center rounded-full border border-white/15 bg-[#0d0e14]/90 backdrop-blur-xl text-rose-400 shadow-xl hover:border-rose-500/50 hover:text-white transition-colors"
        >
          <Music className="h-5 w-5" />
        </button>
      ) : (
        <div className="w-72 rounded-2xl border border-white/15 bg-[#0d0e14]/95 backdrop-blur-xl p-4 shadow-2xl cursor-grab active:cursor-grabbing">
          <div className="flex items-center justify-between gap-2 pb-2.5 border-b border-white/10">
            <div className="flex items-center gap-2 min-w-0">
              <Music className="h-4 w-4 text-rose-400 shrink-0" />
              <span className="font-display text-xs font-bold text-white truncate">
                {currentTrack ? currentTrack.title : 'Soundtrack Player'}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setExpanded(false)}
              aria-label="Collapse music player"
              className="rounded-lg p-1 text-zinc-400 hover:bg-white/10 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {currentTrack ? (
            <div className="mt-3 space-y-3">
              <p className="text-xs text-zinc-400 truncate">
                {currentTrack.artist || 'HOT IN HOT VIDEO'} · Track {trackIndex + 1}/{songs.length}
              </p>

              <div className="flex items-center justify-center gap-3">
                <button
                  type="button"
                  onClick={prevTrack}
                  aria-label="Previous track"
                  className="rounded-lg border border-white/10 bg-white/5 p-2 text-zinc-300 hover:text-white"
                >
                  <SkipBack className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={togglePlay}
                  aria-label={playing ? 'Pause music' : 'Play music'}
                  className="flex h-10 w-10 items-center justify-center rounded-full bg-rose-600 text-white hover:bg-rose-500"
                >
                  {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4 ml-0.5" />}
                </button>
                <button
                  type="button"
                  onClick={nextTrack}
                  aria-label="Next track"
                  className="rounded-lg border border-white/10 bg-white/5 p-2 text-zinc-300 hover:text-white"
                >
                  <SkipForward className="h-4 w-4" />
                </button>
              </div>

              <div className="flex items-center gap-2">
                <Volume2 className="h-3.5 w-3.5 text-zinc-400 shrink-0" />
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={volume}
                  onChange={(e) => setVolume(Number(e.target.value))}
                  aria-label="Music volume"
                  className="flex-1 accent-rose-500 h-1 cursor-pointer"
                />
              </div>

              <div className="flex items-center justify-between gap-1 pt-1">
                {SPEED_OPTIONS.map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => setSpeed(s)}
                    className={`flex-1 rounded-md py-1 font-mono text-[11px] font-semibold transition-colors ${
                      speed === s
                        ? 'bg-rose-600 text-white'
                        : 'bg-white/5 text-zinc-400 hover:text-white'
                    }`}
                  >
                    {s}x
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <p className="mt-3 text-xs text-zinc-400 leading-relaxed">
              No tracks in playlist yet. Admins can add tracks anytime using <code className="text-amber-300">/addsong</code> on Telegram.
            </p>
          )}
        </div>
      )}
    </div>
  );
};
