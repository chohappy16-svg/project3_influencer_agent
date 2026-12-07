import React, { useState, useEffect } from 'react';
import { Mail, X, Sparkles, Loader2, Copy, Check, ExternalLink, Link2 } from 'lucide-react';
import { campaignsApi } from '../api/client';

function detectDefaultOfferType(candidate) {
  const fee = (candidate?.recommended_fee || '').trim();
  if (!fee || fee.includes('무상') || fee.includes('0원') || fee.includes('불가') || fee.includes('확인 필요')) {
    return 'FREE_SEEDING';
  }
  return 'PAID_COLLAB';
}

export default function OutreachDmModal({ candidate, onClose }) {
  const [offerType, setOfferType] = useState('FREE_SEEDING');
  const [tone, setTone] = useState('FRIENDLY_PROFESSIONAL');
  const [additionalPoint, setAdditionalPoint] = useState('');
  const [loading, setLoading] = useState(false);
  const [dmData, setDmData] = useState(null);
  const [editedText, setEditedText] = useState('');
  const [copied, setCopied] = useState(false);
  const [shortening, setShortening] = useState(false);
  const [shortenNotice, setShortenNotice] = useState('');
  const [errorMsg, setErrorMsg] = useState('');

  const fetchOutreachDm = async (target, nextTone, nextOfferType, nextAdditional) => {
    if (!target?.id) return;
    setLoading(true);
    setErrorMsg('');
    setCopied(false);
    try {
      const res = await campaignsApi.generateOutreachDm(target.id, {
        tone: nextTone,
        offer_type: nextOfferType,
        additional_point: nextAdditional?.trim() || null,
      });
      setDmData(res);
      setEditedText(res.dm_text || '');
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '섭외 DM 생성 중 오류가 발생했습니다.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!candidate) return;
    const defaultOffer = detectDefaultOfferType(candidate);
    setOfferType(defaultOffer);
    setTone('FRIENDLY_PROFESSIONAL');
    setAdditionalPoint('');
    setDmData(null);
    setEditedText('');
    setCopied(false);
    setErrorMsg('');
    fetchOutreachDm(candidate, 'FRIENDLY_PROFESSIONAL', defaultOffer, '');
  }, [candidate?.id]);

  if (!candidate) return null;

  const handleCopy = async () => {
    if (!editedText) return;
    try {
      await navigator.clipboard.writeText(editedText);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = editedText;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const handleShortenLink = async () => {
    const match = (editedText || '').match(/https?:\/\/[^\s)>\]]+/);
    if (!match) return;
    const rawUrl = match[0].replace(/[.,!?;:]+$/, '');
    if (rawUrl.includes('tinyurl.com/')) {
      setShortenNotice('이미 단축된 링크입니다.');
      setTimeout(() => setShortenNotice(''), 2000);
      return;
    }
    setShortening(true);
    setShortenNotice('');
    try {
      const res = await campaignsApi.shortenUrl(rawUrl);
      if (res?.short_url) {
        setEditedText((prev) => prev.replace(rawUrl, res.short_url));
        setShortenNotice(res.shortened ? '짧은 링크로 교체됨!' : '추적 파라미터 정리됨');
        setTimeout(() => setShortenNotice(''), 2500);
      }
    } catch {
      setShortenNotice('단축 실패 (원본 유지)');
      setTimeout(() => setShortenNotice(''), 2500);
    } finally {
      setShortening(false);
    }
  };

  const hasUrlInText = /https?:\/\/[^\s)>\]]+/.test(editedText || '');
  const igUrl = `https://ig.me/m/${candidate.instagram_id}`;

  return (
    <div
      className="fixed inset-0 z-50 bg-slate-900/45 backdrop-blur-[1px] flex items-center justify-center p-4"
      onClick={() => !loading && onClose && onClose()}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-lg mx-4 p-6 space-y-4 max-h-[90vh] overflow-y-auto"
      >
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="w-8 h-8 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center">
              <Mail className="w-4 h-4" />
            </span>
            <div>
              <h3 className="text-base font-bold text-brand-navy">맞춤형 섭외 DM 보내기</h3>
              <p className="text-[11px] text-slate-400">
                @{candidate.instagram_id} · 모바일 DM 가독성 최적화 &amp; 협찬 조건 자동 반영
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => onClose && onClose()}
            className="p-1 text-slate-400 hover:text-brand-navy"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* 협찬 조건 토글 (무상 시딩 시 원고료 여지 원천 차단) */}
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => {
              setOfferType('FREE_SEEDING');
              fetchOutreachDm(candidate, tone, 'FREE_SEEDING', additionalPoint);
            }}
            className={`px-3 py-2 rounded-xl border text-xs font-bold transition text-center ${
              offerType === 'FREE_SEEDING'
                ? 'bg-emerald-50 border-emerald-500 text-emerald-800 ring-1 ring-emerald-500'
                : 'bg-white border-slate-200 text-slate-500 hover:bg-slate-50'
            }`}
          >
            🎁 무상 제품 시딩
            <span className="block text-[10px] font-normal opacity-80 mt-0.5">원고료 언급 절대 제외</span>
          </button>
          <button
            type="button"
            disabled={loading}
            onClick={() => {
              setOfferType('PAID_COLLAB');
              fetchOutreachDm(candidate, tone, 'PAID_COLLAB', additionalPoint);
            }}
            className={`px-3 py-2 rounded-xl border text-xs font-bold transition text-center ${
              offerType === 'PAID_COLLAB'
                ? 'bg-sky-50 border-brand-sky text-brand-navy ring-1 ring-brand-sky'
                : 'bg-white border-slate-200 text-slate-500 hover:bg-slate-50'
            }`}
          >
            💰 원고료 포함 유가 협업
            <span className="block text-[10px] font-normal opacity-80 mt-0.5">원고료 협의 문구 포함</span>
          </button>
        </div>

        {/* 어조 & 추가 포인트 선택 바 */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 bg-slate-50 p-3 rounded-xl border border-slate-200/70">
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">DM 어조</label>
            <select
              value={tone}
              onChange={(e) => setTone(e.target.value)}
              disabled={loading}
              className="w-full px-2.5 py-1.5 text-xs rounded-lg border border-slate-200 bg-white text-brand-navy focus:outline-none focus:border-emerald-500"
            >
              <option value="FRIENDLY_PROFESSIONAL">정중하고 세련됨 (기본)</option>
              <option value="WARM_CASUAL">친근하고 다정한 톤</option>
              <option value="HIGH_PREMIUM">격식 있는 프리미엄 톤</option>
            </select>
          </div>
          <div>
            <label className="block text-[11px] font-semibold text-slate-500 mb-1">추가 강조 문구 (선택)</label>
            <input
              type="text"
              value={additionalPoint}
              onChange={(e) => setAdditionalPoint(e.target.value)}
              disabled={loading}
              placeholder="예: 신제품 론칭 사전 체험"
              className="w-full px-2.5 py-1.5 text-xs rounded-lg border border-slate-200 bg-white text-brand-navy focus:outline-none focus:border-emerald-500"
            />
          </div>
          <div className="sm:col-span-2 flex justify-end">
            <button
              type="button"
              disabled={loading}
              onClick={() => fetchOutreachDm(candidate, tone, offerType, additionalPoint)}
              className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 hover:border-emerald-500 hover:text-emerald-700 text-[11px] font-semibold text-slate-600 inline-flex items-center gap-1 transition disabled:opacity-50"
            >
              <Sparkles className="w-3 h-3" /> 조건 반영해 다시 생성
            </button>
          </div>
        </div>

        {errorMsg && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700">
            {errorMsg}
          </div>
        )}

        {loading ? (
          <div className="py-10 flex flex-col items-center justify-center gap-2.5 text-slate-500">
            <Loader2 className="w-6 h-6 text-emerald-600 animate-spin" />
            <span className="text-xs font-semibold text-brand-navy">
              @{candidate.instagram_id}님만을 위한 맞춤형 섭외 DM을 작성 중입니다...
            </span>
          </div>
        ) : (
          <div className="space-y-3">
            {dmData?.dm_subject && (
              <div className="px-3.5 py-2 rounded-xl bg-emerald-50/60 border border-emerald-100 text-xs font-bold text-brand-navy">
                {dmData.dm_subject}
              </div>
            )}
            <div>
              <div className="flex items-center justify-between gap-2 mb-1">
                <label className="text-[11px] font-semibold text-slate-500">
                  DM 본문 (직접 수정 후 복사할 수 있습니다)
                </label>
                <div className="flex items-center gap-2">
                  {shortenNotice && (
                    <span className="text-[10px] font-semibold text-emerald-600">{shortenNotice}</span>
                  )}
                  {hasUrlInText && (
                    <button
                      type="button"
                      disabled={shortening}
                      onClick={handleShortenLink}
                      title="DM 안의 긴 제품 링크를 짧은 링크(tinyurl)로 자동 변환합니다"
                      className="px-2 py-0.5 rounded-md border border-slate-200 bg-white hover:border-brand-sky hover:text-brand-navy text-[10px] font-semibold text-slate-600 inline-flex items-center gap-1 transition disabled:opacity-50"
                    >
                      {shortening ? (
                        <Loader2 className="w-3 h-3 animate-spin" />
                      ) : (
                        <Link2 className="w-3 h-3 text-brand-sky" />
                      )}
                      링크 단축
                    </button>
                  )}
                  {dmData?.model_used && (
                    <span className="text-[10px] text-slate-400">생성 엔진: {dmData.model_used}</span>
                  )}
                </div>
              </div>
              <textarea
                rows={10}
                value={editedText}
                onChange={(e) => setEditedText(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-slate-50/40 focus:bg-white p-3.5 text-xs text-slate-700 leading-relaxed focus:outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/15 transition"
              />
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <a
            href={igUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="px-3.5 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:border-brand-navy hover:text-brand-navy inline-flex items-center gap-1.5 transition"
          >
            인스타 DM 열기 <ExternalLink className="w-3.5 h-3.5" />
          </a>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onClose && onClose()}
              className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50"
            >
              닫기
            </button>
            <button
              type="button"
              disabled={loading || !editedText}
              onClick={handleCopy}
              className={`px-4 py-2 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 transition disabled:opacity-50 ${
                copied
                  ? 'bg-emerald-600 text-white'
                  : 'bg-brand-navy hover:bg-slate-800 text-white'
              }`}
            >
              {copied ? (
                <>
                  <Check className="w-3.5 h-3.5" /> 복사되었습니다!
                </>
              ) : (
                <>
                  <Copy className="w-3.5 h-3.5" /> 클립보드 복사
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
