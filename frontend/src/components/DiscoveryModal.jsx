import React, { useState, useEffect } from 'react';
import {
  Sparkles,
  X,
  Search,
  Loader2,
  CheckSquare,
  Square,
  ExternalLink,
  ArrowRight,
  GitBranch,
  AlertCircle,
} from 'lucide-react';
import { campaignsApi } from '../api/client';

const TIER_OPTIONS = [
  { id: 'ALL', label: '전체 구간' },
  { id: 'NANO', label: '나노 (~1만)' },
  { id: 'MICRO', label: '마이크로 (1만~5만)' },
  { id: 'MID_PLUS', label: '미드 이상 (5만+)' },
];

export default function DiscoveryModal({ open, campaign, onClose, onAnalyzeComplete }) {
  const [seedKeyword, setSeedKeyword] = useState('');
  const [targetCount, setTargetCount] = useState(5);
  const [followerTier, setFollowerTier] = useState('ALL');
  const [discovering, setDiscovering] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [discoveryRes, setDiscoveryRes] = useState(null);
  const [selectedIds, setSelectedIds] = useState([]);

  useEffect(() => {
    if (open && campaign) {
      setSeedKeyword(campaign.product_name || campaign.title || '');
      setTargetCount(5);
      setFollowerTier('ALL');
      setErrorMsg('');
      setDiscoveryRes(null);
      setSelectedIds([]);
    }
  }, [open, campaign?.id]);

  if (!open || !campaign) return null;

  const handleRunDiscovery = async (e) => {
    e.preventDefault();
    if (!seedKeyword.trim() || discovering) return;
    setDiscovering(true);
    setErrorMsg('');
    setDiscoveryRes(null);
    setSelectedIds([]);
    try {
      const res = await campaignsApi.discoverCandidates(campaign.id, {
        seed_keyword: seedKeyword.trim(),
        target_count: Number(targetCount),
        follower_tier: followerTier,
        max_iterations: 3,
      });
      setDiscoveryRes(res);
      setSelectedIds((res.candidates || []).map((c) => c.instagram_id));
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'AI 후보 자동 발굴 중 오류가 발생했습니다.');
    } finally {
      setDiscovering(false);
    }
  };

  const toggleId = (igId) => {
    setSelectedIds((prev) =>
      prev.includes(igId) ? prev.filter((x) => x !== igId) : [...prev, igId]
    );
  };

  const handleStartAnalyze = async () => {
    if (selectedIds.length === 0 || analyzing) return;
    setAnalyzing(true);
    setErrorMsg('');
    try {
      const res = await campaignsApi.analyzeDiscovered(campaign.id, selectedIds);
      onClose && onClose();
      onAnalyzeComplete && onAnalyzeComplete(res);
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '선택한 후보 정밀 분석 중 오류가 발생했습니다.');
    } finally {
      setAnalyzing(false);
    }
  };

  const formatFollowers = (n) => {
    if (!n || n <= 0) return '—';
    if (n >= 10000) return `${(n / 10000).toFixed(1)}만`;
    return `${n.toLocaleString()}명`;
  };

  const candidates = discoveryRes?.candidates || [];
  const stepLogs = discoveryRes?.step_logs || [];

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-[1px] flex items-center justify-center p-4"
      onClick={() => !discovering && !analyzing && onClose && onClose()}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-2xl mx-4 p-6 space-y-5 max-h-[90vh] overflow-y-auto"
      >
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="w-9 h-9 rounded-xl bg-sky-50 text-brand-sky flex items-center justify-center">
              <Sparkles className="w-5 h-5" />
            </span>
            <div>
              <h3 className="text-base font-bold text-brand-navy">AI 후보 자동 발굴 (LangGraph 에이전트)</h3>
              <p className="text-[11px] text-slate-400">
                목표 인원이 채워질 때까지 AI가 검색 키워드를 확장하며 공개·활성 크리에이터만 자동 선별합니다.
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={discovering || analyzing}
            onClick={() => onClose && onClose()}
            className="p-1 text-slate-400 hover:text-brand-navy disabled:opacity-40"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Search Form */}
        <form onSubmit={handleRunDiscovery} className="bg-slate-50/80 border border-slate-200/80 rounded-xl p-4 space-y-3.5">
          <div>
            <label className="block text-xs font-bold text-brand-navy mb-1.5">
              탐색 키워드 / 제품 컨셉 *
            </label>
            <input
              type="text"
              required
              value={seedKeyword}
              onChange={(e) => setSeedKeyword(e.target.value)}
              disabled={discovering || analyzing}
              placeholder="예: 저자극 시카 수분 앰플, 민감성 스킨케어"
              className="w-full px-3.5 py-2.5 text-sm bg-white rounded-xl border border-slate-200 focus:outline-none focus:border-brand-sky"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">목표 발굴 인원</label>
              <div className="grid grid-cols-3 gap-1.5">
                {[3, 5, 10].map((cnt) => (
                  <button
                    key={cnt}
                    type="button"
                    disabled={discovering || analyzing}
                    onClick={() => setTargetCount(cnt)}
                    className={`py-2 rounded-lg text-xs font-bold border transition ${
                      targetCount === cnt
                        ? 'bg-brand-navy text-white border-brand-navy'
                        : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-100'
                    }`}
                  >
                    {cnt}명
                  </button>
                ))}
              </div>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-600 mb-1">희망 팔로워 구간</label>
              <select
                value={followerTier}
                onChange={(e) => setFollowerTier(e.target.value)}
                disabled={discovering || analyzing}
                className="w-full px-3 py-2 text-xs font-semibold rounded-lg border border-slate-200 bg-white text-brand-navy focus:outline-none focus:border-brand-sky"
              >
                {TIER_OPTIONS.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex justify-end pt-1">
            <button
              type="submit"
              disabled={discovering || analyzing || !seedKeyword.trim()}
              className="px-5 py-2.5 rounded-xl bg-brand-sky hover:bg-sky-600 text-white text-xs font-bold inline-flex items-center gap-1.5 transition disabled:opacity-50"
            >
              {discovering ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" /> AI 탐색 루프 가동 중...
                </>
              ) : (
                <>
                  <Search className="w-3.5 h-3.5" /> 자동 발굴 시작
                </>
              )}
            </button>
          </div>
        </form>

        {errorMsg && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 flex items-center gap-2 text-xs text-rose-700">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {discovering && (
          <div className="py-8 flex flex-col items-center justify-center gap-2.5 text-center">
            <Loader2 className="w-7 h-7 text-brand-sky animate-spin" />
            <div className="text-xs font-bold text-brand-navy">
              LangGraph 에이전트가 브랜드·기업 계정을 제외하고 크리에이터를 탐색하고 있습니다...
            </div>
            <p className="text-[11px] text-slate-400">
              비공개·브랜드 공식 계정을 자동 제외하고 개인 크리에이터와 정보성 매거진만 선별 중입니다 (약 8~18초 소요)
            </p>
          </div>
        )}

        {discoveryRes && !discovering && (
          <div className="space-y-4">
            {/* Step Logs (LangGraph 조건부 루프 탐색 과정) */}
            {stepLogs.length > 0 && (
              <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200/80 space-y-2">
                <div className="flex items-center gap-1.5 text-[11px] font-bold text-brand-navy">
                  <GitBranch className="w-3.5 h-3.5 text-brand-sky" />
                  LangGraph 에이전트 탐색 로그 ({discoveryRes.rounds_executed}라운드 실행)
                </div>
                <div className="space-y-1.5">
                  {stepLogs.map((log) => (
                    <div
                      key={log.round}
                      className="text-[11px] bg-white rounded-lg px-3 py-2 border border-slate-100 flex flex-col gap-0.5"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-brand-navy">Round {log.round}</span>
                        <span className="text-slate-500">
                          검색 {log.raw_found}건 ➔ 검증 통과{' '}
                          <strong className="text-brand-mint">+{log.verified_added}명</strong> (누적 {log.total_verified}명)
                        </span>
                      </div>
                      <div className="text-[10px] text-slate-400 truncate">
                        검색어: {(log.queries || []).join(' / ')}
                      </div>
                      <div className="text-[10px] text-sky-700 font-medium">{log.note}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Discovered Candidates List */}
            {candidates.length === 0 ? (
              <div className="p-6 text-center rounded-xl border border-slate-200 text-xs text-slate-500">
                {discoveryRes.message}
              </div>
            ) : (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-brand-navy">
                    발굴된 공개 크리에이터 ({candidates.length}명)
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedIds(
                        selectedIds.length === candidates.length
                          ? []
                          : candidates.map((c) => c.instagram_id)
                      )
                    }
                    className="text-[11px] font-semibold text-brand-sky hover:underline"
                  >
                    {selectedIds.length === candidates.length ? '전체 해제' : '전체 선택'}
                  </button>
                </div>

                <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden max-h-64 overflow-y-auto">
                  {candidates.map((c) => {
                    const checked = selectedIds.includes(c.instagram_id);
                    return (
                      <div
                        key={c.instagram_id}
                        onClick={() => toggleId(c.instagram_id)}
                        className={`p-3 flex items-center gap-3 cursor-pointer transition ${
                          checked ? 'bg-sky-50/50' : 'bg-white hover:bg-slate-50'
                        }`}
                      >
                        <span className="text-brand-sky shrink-0">
                          {checked ? <CheckSquare className="w-4 h-4" /> : <Square className="w-4 h-4 text-slate-300" />}
                        </span>
                        <div className="w-10 h-10 rounded-lg overflow-hidden bg-slate-100 border border-slate-200 shrink-0 flex items-center justify-center">
                          {c.thumbnail_url ? (
                            <img
                              src={c.thumbnail_url}
                              alt={c.instagram_id}
                              className="w-full h-full object-cover"
                              onError={(e) => {
                                e.currentTarget.style.display = 'none';
                              }}
                            />
                          ) : (
                            <span className="text-[10px] font-bold text-slate-400">
                              {c.instagram_id.slice(0, 2).toUpperCase()}
                            </span>
                          )}
                        </div>
                        <div className="flex-1 min-w-0">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="text-xs font-bold text-brand-navy truncate">@{c.instagram_id}</span>
                            {c.account_type === 'CURATION_MAGAZINE' ? (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 font-bold whitespace-nowrap">
                                📰 정보성 매거진
                              </span>
                            ) : (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-sky-50 text-brand-sky border border-sky-200 font-bold whitespace-nowrap">
                                👤 크리에이터
                              </span>
                            )}
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 font-semibold whitespace-nowrap">
                              팔로워 {formatFollowers(c.followers_count)}
                            </span>
                            <span className="text-[10px] text-slate-400">R{c.discovered_round}</span>
                          </div>
                          <div className="text-[11px] text-slate-500 truncate mt-0.5">
                            {c.full_name} {c.bio ? `· ${c.bio}` : ''}
                          </div>
                        </div>
                        <a
                          href={`https://www.instagram.com/${c.instagram_id}/`}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="p-1.5 text-slate-400 hover:text-brand-sky shrink-0"
                          title="인스타그램 열기"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Footer Actions */}
        <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
          <button
            type="button"
            disabled={discovering || analyzing}
            onClick={() => onClose && onClose()}
            className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"
          >
            닫기
          </button>
          {candidates.length > 0 && (
            <button
              type="button"
              disabled={selectedIds.length === 0 || analyzing || discovering}
              onClick={handleStartAnalyze}
              className="px-5 py-2.5 rounded-xl bg-brand-navy hover:bg-slate-800 text-white text-xs font-bold inline-flex items-center gap-1.5 transition disabled:opacity-40"
            >
              {analyzing ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" /> AI 정밀 분석 중...
                </>
              ) : (
                <>
                  선택한 {selectedIds.length}명 AI 정밀 분석 시작 <ArrowRight className="w-3.5 h-3.5" />
                </>
              )}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
