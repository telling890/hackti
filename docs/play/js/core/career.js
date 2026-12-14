/* HACKTI 生涯记录（浏览器 localStorage）。 */
(function (global) {
  'use strict';
  const ZDD = (global.ZDD = global.ZDD || {});
  const KEY = 'hackti.career.v1';
  const RANKS = [
    [0, 'SCRIPT KIDDIE'],
    [250, 'OPERATOR'],
    [600, 'SPECIALIST'],
    [1000, 'RED TEAM LEAD'],
    [1600, 'GHOST'],
  ];

  class Career {
    constructor() {
      this.points = 0;
      this.wins = 0;
      this.losses = 0;
      this.streak = 0;
      this.bestStreak = 0;
      this.matches = 0;
      this.load();
    }

    load() {
      try {
        const data = JSON.parse(localStorage.getItem(KEY) || '{}');
        this.points = Number(data.points) || 0;
        this.wins = Number(data.wins) || 0;
        this.losses = Number(data.losses) || 0;
        this.streak = Number(data.streak) || 0;
        this.bestStreak = Number(data.bestStreak) || 0;
        this.matches = Number(data.matches) || 0;
      } catch (error) {
        // ignore
      }
    }

    save() {
      try {
        localStorage.setItem(KEY, JSON.stringify({
          points: this.points,
          wins: this.wins,
          losses: this.losses,
          streak: this.streak,
          bestStreak: this.bestStreak,
          matches: this.matches,
        }));
      } catch (error) {
        // ignore
      }
    }

    get rank() {
      let current = RANKS[0][1];
      for (const [threshold, name] of RANKS) {
        if (this.points >= threshold) current = name;
      }
      return current;
    }

    get nextRank() {
      for (const [threshold, name] of RANKS) {
        if (this.points < threshold) return [name, threshold - this.points];
      }
      return null;
    }

    record(win, difficulty) {
      this.matches += 1;
      let delta;
      if (win) {
        this.wins += 1;
        this.streak += 1;
        this.bestStreak = Math.max(this.bestStreak, this.streak);
        delta = difficulty === 'hard' ? 40 : (difficulty === 'easy' ? 25 : 30);
      } else {
        this.losses += 1;
        this.streak = 0;
        delta = -15;
      }
      this.points = Math.max(0, this.points + delta);
      this.save();
      return delta;
    }

    summary() {
      return `${this.rank} · ${this.points} pts · ${this.wins}W/${this.losses}L · streak ${this.streak}`;
    }
  }

  ZDD.Career = Career;
})(typeof globalThis !== 'undefined' ? globalThis : this);
