/**
 * [InfluenceOps] BatchOutreachDmModal.jsx
 * ==============================================================================
 * 체크박스로 다중 선택한 후보들의 1:1 맞춤형 섭외 DM을 병렬 일괄 생성하고,
 * 계정별 편집 -> [복사 & 인스타 DM 열기 ↗] -> 다음 계정 자동 이동 연속 발송 큐 모달
 * ==============================================================================
 */

import React, { useState, useEffect, useCallback } from 'react';
import {
  X,
  Mail,
  Sparkles,
  Copy,
  Check,
  ExternalLink,
  Loader2,
  RefreshCw,
  CheckCircle2,
  Gift,
  Coins,
  Link2,
} from 'lucide-react';
import { campaignsApi } from '../api/client';

export default function BatchOutreachDmModal({
  candidates = [],
  onClose,
  onCandidateContacted,
}) {
  const [offerType, setOfferType] = useState('FREE_SEEDING'); // 'FREE_SEEDING' | 'PAID_COLLAB'
  const [tone, setTone] = useState('FRIENDLY_PROFESSIONAL');
  const [activeIdx, setActiveIdx] = useState(0);

  // { [resultId]: { loading, subject, text, error, sent } }
  const [drafts, setDrafts] = useState({});
  const [copiedId, setCopiedId] = useState(null);
  const [shorteningId, setShorteningId] = useState(null);
  const [shortenNotice, setShortenNotice] = useState('');

  const generateAllDrafts = useCallback(
    async (targetOffer, targetTone) => {
      if (!candidates.length) return;
      const initMap = {};
      candidates.forEach((c) => {
        initMap[c.id] = {
          loading: true,
          subject: '',
          text: '',
          error: '',
          sent: false,
        };
      });
      setDrafts(initMap);

      await Promise.all(
        candidates.map(async (c) => {
          try {
            const res = await campaignsApi.generateOutreachDm(c.id, {
              tone: targetTone,
              offer_type: targetOffer,
              additional_point: '',
            });
            setDrafts((prev) => ({
              ...prev,
              [c.id]: {
                ...(prev[c.id] || {}),
                loading: false,
                subject: res.dm_subject || '',
                text: res.dm_text || '',
                error: '',
              },
            }));
          } catch (err) {
            setDrafts((prev) => ({
              ...prev,
              [c.id]: {
                ...(prev[c.id] || {}),
                loading: false,
                error: err.response?.data?.detail || 'DM 생성 중 오류가 발생했습니다.',
              },
            }));
          }
        })
      );
    },
    [candidates]
  );

  useEffect(() => {
    generateAllDrafts(offerType, tone);
  }, [generateAllDrafts, offerType, tone]);

  if (!candidates.length) return null;

  const current = candidates[activeIdx] || candidates[0];
  const currentDraft = drafts[current.id] || { loading: true, subject: '', text: '', error: '', sent: false };
  const sentCount = candidates.filter((c) => drafts[c.id]?.sent).length;
  const igDmUrl = `https://ig.me/m/${current.instagram_id}`;

  const handleCopyAndOpenDm = async () => {
    const text = (currentDraft.text || '').trim();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }

    setCopiedId(current.id);
    setTimeout(() => setCopiedId(null), 1800);

    // 1) 인스타그램 DM 대화방 직행 딥링크 오픈
    window.open(igDmUrl, '_blank', 'noopener,noreferrer');

    // 2) 단일 파이프라인 연동: DM 발송 클릭 시 자동으로 '진행 후보(APPROVED + NEGOTIATING)' 반영
    setDrafts((prev) => ({
      ...prev,
      [current.id]: { ...(prev[current.id] || {}), sent: true },
    }));

    try {
      const nextStatus =
        current.negotiation_status === 'ACCEPTED' ? 'ACCEPTED' : 'NEGOTIATING';
      await Promise.all([
        current.approval_state !== 'APPROVED'
          ? campaignsApi.decide(current.id, 'APPROVED')
          : Promise.resolve(),
        campaignsApi.updateOperations(current.id, {
          negotiation_status: nextStatus,
        }),
      ]);
      if (onCandidateContacted) {
        onCandidateContacted(current.id, {
          approval_state: 'APPROVED',
          negotiation_status: nextStatus,
        });
      }
    } catch {
      // ignore background sync error
    }

    // 3) 아직 안 보낸 다음 계정으로 자동 포커스 이동
    const nextUnsentIdx = candidates.findIndex(
      (c, i) => i > activeIdx && !drafts[c.id]?.sent
    );
    if (nextUnsentIdx !== -1) {
      setTimeout(() => setActiveIdx(nextUnsentIdx), 350);
    }
  };

  const handleShortenCurrentLink = async () => {
    const text = currentDraft.text || '';
    const match = text.match(/https?:\/\/[^\s)>\]]+/);
    if (!match) return;
    const rawUrl = match[0].replace(/[.,!?;:]+$/, '');
    if (rawUrl.includes('tinyurl.com/')) {
      setShortenNotice('이미 단축된 링크입니다.');
      setTimeout(() => setShortenNotice(''), 2000);
      return;
    }
    setShorteningId(current.id);
    setShortenNotice('');
    try {
      const res = await campaignsApi.shortenUrl(rawUrl);
      if (res?.short_url) {
        // 동일한 제품 링크가 포함된 모든 대기열 초안에도 한 번에 단축 링크 반영
        setDrafts((prev) => {
          const next = { ...prev };
          Object.keys(next).forEach((key) => {
            if (next[key]?.text && next[key].text.includes(rawUrl)) {
              next[key] = {
                ...next[key],
                text: next[key].text.split(rawUrl).join(res.short_url),
              };
            }
          });
          return next;
        });
        setShortenNotice(res.shortened ? '링크 단축 완료 (전체 반영)' : '추적 파라미터 정리됨');
        setTimeout(() => setShortenNotice(''), 2500);
      }
    } catch {
      setShortenNotice('단축 실패');
      setTimeout(() => setShortenNotice(''), 2000);
    } finally {
      setShorteningId(null);
    }
  };

  const hasUrlInCurrent = /https?:\/\/[^\s)>\]]+/.test(currentDraft.text || '');

  const handleRegenerateCurrent = async () => {
    setDrafts((prev) => ({
      ...prev,
      [current.id]: { ...(prev[current.id] || {}), loading: true, error: '' },
    }));
    try {
      const res = await campaignsApi.generateOutreachDm(current.id, {
        tone,
        offer_type: offerType,
        additional_point: '',
      });
      setDrafts((prev) => ({
        ...prev,
        [current.id]: {
          ...(prev[current.id] || {}),
          loading: false,
          subject: res.dm_subject || '',
          text: res.dm_text || '',
          error: '',
        },
      }));
    } catch (err) {
      setDrafts((prev) => ({
        ...prev,
        [current.id]: {
          ...(prev[current.id] || {}),
          loading: false,
          error: err.response?.data?.detail || '재생성 중 오류가 발생했습니다.',
        },
      }));
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-[1px] flex items-center justify-center p-3 sm:p-4"
      onClick={() => onClose && onClose()}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-3xl max-h-[92vh] flex flex-col overflow-hidden"
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="w-9 h-9 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center shrink-0">
              <Mail className="w-4 h-4" />
            </span>
            <div className="min-w-0">
              <h3 className="text-base font-bold text-brand-navy truncate">
                일괄 맞춤형 DM 연속 발송 ({sentCount}/{candidates.length} 완료)
              </h3>
              <p className="text-[11px] text-slate-400">
                모든 후보의 1:1 DM을 병렬 생성했습니다. 내용 확인·수정 후 버튼 1번으로 복사 및 DM 대화창으로 이동하세요.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => onClose && onClose()}
            className="p-1.5 rounded-lg text-slate-400 hover:text-brand-navy shrink-0"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Global Offer & Tone Controls */}
        <div className="px-5 py-3 bg-slate-50/70 border-b border-slate-100 flex flex-wrap items-center justify-between gap-2.5">
          <div className="inline-flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setOfferType('FREE_SEEDING')}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold inline-flex items-center gap-1 border transition ${
                offerType === 'FREE_SEEDING'
                  ? 'bg-emerald-50 border-emerald-500 text-emerald-800'
                  : 'bg-white border-slate-200 text-slate-500 hover:bg-slate-50'
              }`}
            >
              <Gift className="w-3.5 h-3.5" /> 무상 시딩 (원고료 없음)
            </button>
            <button
              type="button"
              onClick={() => setOfferType('PAID_COLLAB')}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold inline-flex items-center gap-1 border transition ${
                offerType === 'PAID_COLLAB'
                  ? 'bg-sky-50 border-brand-sky text-brand-navy'
                  : 'bg-white border-slate-200 text-slate-500 hover:bg-slate-50'
              }`}
            >
              <Coins className="w-3.5 h-3.5" /> 유가 협업 (원고료 협의)
            </button>
          </div>

          <select
            value={tone}
            onChange={(e) => setTone(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-200 bg-white text-xs font-semibold text-brand-navy focus:outline-none focus:border-brand-sky"
          >
            <option value="FRIENDLY_PROFESSIONAL">정중하고 세련됨 (기본)</option>
            <option value="WARM_CASUAL">친근하고 다정함</option>
            <option value="HIGH_PREMIUM">고급·프리미엄 톤</option>
          </select>
        </div>

        {/* Body: Left Queue + Right Editable DM */}
        <div className="flex-1 overflow-y-auto grid grid-cols-1 md:grid-cols-12 divide-y md:divide-y-0 md:divide-x divide-slate-100">
          {/* Queue List */}
          <div className="md:col-span-4 p-3 space-y-1.5 bg-slate-50/40 max-h-44 md:max-h-none overflow-y-auto">
            <div className="text-[11px] font-bold text-slate-400 px-2 pb-1">
              발송 대기열 ({candidates.length}명)
            </div>
            {candidates.map((c, idx) => {
              const d = drafts[c.id];
              const isActive = idx === activeIdx;
              const isSent = Boolean(d?.sent);
              const isLoading = !d || d.loading;
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setActiveIdx(idx)}
                  className={`w-full text-left px-3 py-2.5 rounded-xl border transition flex items-center justify-between gap-2 ${
                    isActive
                      ? 'bg-white border-brand-sky shadow-xs ring-1 ring-brand-sky/30'
                      : isSent
                      ? 'bg-emerald-50/50 border-emerald-200/70 text-emerald-800'
                      : 'bg-white/70 border-slate-200/70 hover:bg-white'
                  }`}
                >
                  <div className="min-w-0">
                    <div className="text-xs font-bold text-brand-navy truncate">
                      {idx + 1}. @{c.instagram_id}
                    </div>
                    <div className="text-[10px] text-slate-400 truncate">
                      {c.overall_match_percentage}% · {c.recommended_fee || '원고료 확인'}
                    </div>
                  </div>
                  <div className="shrink-0">
                    {isSent ? (
                      <CheckCircle2 className="w-4 h-4 text-brand-mint" />
                    ) : isLoading ? (
                      <Loader2 className="w-3.5 h-3.5 text-brand-sky animate-spin" />
                    ) : (
                      <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                        준비됨
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          {/* Active Candidate DM Editor */}
          <div className="md:col-span-8 p-5 space-y-3.5 flex flex-col">
            <div className="flex items-center justify-between gap-2">
              <div>
                <div className="text-sm font-extrabold text-brand-navy flex items-center gap-1.5">
                  @{current.instagram_id}
                  {currentDraft.sent && (
                    <span className="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-bold">
                      발송 완료 · 진행 후보 등록됨
                    </span>
                  )}
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5">
                  내용을 자유롭게 수정한 뒤 아래 버튼을 누르면 복사 + DM 대화방 이동 + 다음 계정으로 자동 넘어갑니다.
                </div>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {shortenNotice && (
                  <span className="text-[10px] font-semibold text-emerald-600">{shortenNotice}</span>
                )}
                {hasUrlInCurrent && !currentDraft.loading && (
                  <button
                    type="button"
                    disabled={shorteningId === current.id}
                    onClick={handleShortenCurrentLink}
                    title="DM 안의 긴 제품 링크를 짧은 링크(tinyurl)로 일괄 변환합니다"
                    className="px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:border-brand-sky hover:text-brand-navy text-[11px] font-semibold text-slate-600 inline-flex items-center gap-1 transition disabled:opacity-50"
                  >
                    {shorteningId === current.id ? (
                      <Loader2 className="w-3 h-3 animate-spin" />
                    ) : (
                      <Link2 className="w-3 h-3 text-brand-sky" />
                    )}
                    링크 단축
                  </button>
                )}
                <button
                  type="button"
                  disabled={currentDraft.loading}
                  onClick={handleRegenerateCurrent}
                  className="px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-[11px] font-semibold text-slate-600 inline-flex items-center gap-1 shrink-0 disabled:opacity-50"
                >
                  <RefreshCw className={`w-3 h-3 ${currentDraft.loading ? 'animate-spin' : ''}`} />
                  다시 생성
                </button>
              </div>
            </div>

            {currentDraft.loading ? (
              <div className="flex-1 min-h-[220px] rounded-xl border border-slate-200 bg-slate-50 flex flex-col items-center justify-center gap-2 text-xs text-slate-500">
                <Loader2 className="w-5 h-5 text-brand-sky animate-spin" />
                <span>@{current.instagram_id}님 맞춤 DM 생성 중...</span>
              </div>
            ) : currentDraft.error ? (
              <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700">
                {currentDraft.error}
              </div>
            ) : (
              <textarea
                rows={10}
                value={currentDraft.text}
                onChange={(e) =>
                  setDrafts((prev) => ({
                    ...prev,
                    [current.id]: { ...(prev[current.id] || {}), text: e.target.value },
                  }))
                }
                className="w-full flex-1 rounded-xl border border-slate-200 bg-slate-50/40 focus:bg-white p-3.5 text-sm text-brand-navy leading-relaxed focus:outline-none focus:border-brand-sky transition"
              />
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <button
                type="button"
                onClick={() => setActiveIdx((i) => Math.max(0, i - 1))}
                disabled={activeIdx === 0}
                className="px-3 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-40"
              >
                ← 이전 계정
              </button>

              <button
                type="button"
                disabled={currentDraft.loading || !currentDraft.text}
                onClick={handleCopyAndOpenDm}
                className="flex-1 sm:flex-initial px-5 py-2.5 rounded-xl bg-brand-mint hover:bg-emerald-600 text-white text-xs font-bold inline-flex items-center justify-center gap-1.5 shadow-sm transition disabled:opacity-50"
              >
                {copiedId === current.id ? (
                  <>
                    <Check className="w-4 h-4" /> 복사됨 · DM 대화방 열림!
                  </>
                ) : (
                  <>
                    <Copy className="w-3.5 h-3.5" /> 복사 &amp; @{current.instagram_id} DM 열기{' '}
                    <ExternalLink className="w-3.5 h-3.5" />
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => setActiveIdx((i) => Math.min(candidates.length - 1, i + 1))}
                disabled={activeIdx >= candidates.length - 1}
                className="px-3 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-40"
              >
                다음 계정 →
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
