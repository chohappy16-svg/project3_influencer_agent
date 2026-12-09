import React, { useState, useEffect } from 'react';
import {
  Truck,
  Calendar,
  ExternalLink,
  Save,
  Loader2,
  CheckCircle2,
  XCircle,
  Sparkles,
  Copy,
  Check,
  ShieldCheck,
  MessageSquare,
  AlertTriangle,
} from 'lucide-react';
import { campaignsApi } from '../api/client';

const CARRIER_OPTIONS = [
  'CJ대한통운',
  '우체국택배',
  '한진택배',
  '로젠택배',
  '롯데택배',
  'GS25편의점택배',
  'CU편의점택배',
];

const NEGOTIATION_OPTIONS = [
  { id: 'PENDING', label: '미정', style: 'bg-slate-100 text-slate-600 border-slate-200' },
  { id: 'NEGOTIATING', label: '조건 조율중', style: 'bg-amber-50 text-amber-700 border-amber-200' },
  { id: 'ACCEPTED', label: '섭외 확정', style: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  { id: 'REJECTED', label: '거절', style: 'bg-rose-50 text-rose-700 border-rose-200' },
];

export function computeDDay(dueDateStr) {
  if (!dueDateStr) return null;
  const parsed = new Date(`${dueDateStr}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const diffDays = Math.round((parsed.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
  if (diffDays === 0) return { label: 'D-Day', urgent: true, overdue: false };
  if (diffDays > 0) return { label: `D-${diffDays}`, urgent: diffDays <= 3, overdue: false };
  return { label: `D+${Math.abs(diffDays)} 초과`, urgent: true, overdue: true };
}

export function NegotiationBadge({ status }) {
  if (!status || status === 'PENDING') return null;
  const found = NEGOTIATION_OPTIONS.find((o) => o.id === status);
  if (!found) return null;
  return (
    <span className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold border whitespace-nowrap ${found.style}`}>
      {found.label}
    </span>
  );
}

export function DueDateBadge({ dueDate, isHumanConfirmed }) {
  if (isHumanConfirmed) {
    return (
      <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] font-bold bg-emerald-600 text-white whitespace-nowrap">
        ✓ 검수완료
      </span>
    );
  }
  const d = computeDDay(dueDate);
  if (!d) return null;
  return (
    <span
      className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold border whitespace-nowrap ${
        d.overdue
          ? 'bg-rose-50 text-rose-700 border-rose-200'
          : d.urgent
          ? 'bg-amber-50 text-amber-700 border-amber-200'
          : 'bg-sky-50 text-brand-sky border-sky-200'
      }`}
    >
      마감 {d.label}
    </span>
  );
}

function addSevenDays(dateStr) {
  if (!dateStr) return '';
  const dt = new Date(`${dateStr}T00:00:00`);
  if (Number.isNaN(dt.getTime())) return '';
  dt.setDate(dt.getDate() + 7);
  return dt.toISOString().split('T')[0];
}

export function ShippingStatusBadge({ status, deliveredAt }) {
  if (status === 'DELIVERED') {
    const shortDate = deliveredAt ? deliveredAt.slice(5).replace('-', '.') : '';
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-bold border bg-emerald-50 text-emerald-700 border-emerald-200 whitespace-nowrap">
        배송완료{shortDate ? ` (${shortDate})` : ''}
      </span>
    );
  }
  if (status === 'SHIPPED') {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-bold border bg-sky-50 text-sky-700 border-sky-200 whitespace-nowrap">
        배송중
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-semibold border bg-slate-50 text-slate-500 border-slate-200 whitespace-nowrap">
      발송 전
    </span>
  );
}

export function OperationsTabPanel({ detail, onSynced }) {
  const [negotiationStatus, setNegotiationStatus] = useState(detail.negotiation_status || 'PENDING');
  const [negotiationMemo, setNegotiationMemo] = useState(detail.negotiation_memo || '');
  const [trackingCarrier, setTrackingCarrier] = useState(detail.tracking_carrier || '');
  const [trackingNumber, setTrackingNumber] = useState(detail.tracking_number || '');
  const [shippingStatus, setShippingStatus] = useState(detail.shipping_status || 'NOT_SHIPPED');
  const [shippedAt, setShippedAt] = useState(detail.shipped_at || '');
  const [deliveredAt, setDeliveredAt] = useState(detail.delivered_at || '');
  const [dueDate, setDueDate] = useState(detail.due_date || '');
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    setNegotiationStatus(detail.negotiation_status || 'PENDING');
    setNegotiationMemo(detail.negotiation_memo || '');
    setTrackingCarrier(detail.tracking_carrier || '');
    setTrackingNumber(detail.tracking_number || '');
    setShippingStatus(detail.shipping_status || 'NOT_SHIPPED');
    setShippedAt(detail.shipped_at || '');
    setDeliveredAt(detail.delivered_at || '');
    setDueDate(detail.due_date || '');
  }, [detail.id, detail.negotiation_status, detail.negotiation_memo, detail.tracking_carrier, detail.tracking_number, detail.shipping_status, detail.shipped_at, detail.delivered_at, detail.due_date]);

  const isShippingUnlocked = negotiationStatus === 'ACCEPTED';

  const handleShippedAtChange = (val) => {
    setShippedAt(val);
    if (val) {
      if (shippingStatus === 'NOT_SHIPPED') setShippingStatus('SHIPPED');
      setDueDate(addSevenDays(val));
    }
  };

  const handleShippingStatusChange = (nextStatus) => {
    setShippingStatus(nextStatus);
    if (nextStatus === 'DELIVERED') {
      const today = new Date().toISOString().split('T')[0];
      const nextDel = deliveredAt || today;
      setDeliveredAt(nextDel);
      setDueDate(addSevenDays(nextDel));
    } else if (nextStatus === 'NOT_SHIPPED') {
      setDeliveredAt('');
    }
  };

  const handleDeliveredAtChange = (val) => {
    setDeliveredAt(val);
    if (val) {
      setShippingStatus('DELIVERED');
      setDueDate(addSevenDays(val));
    }
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setNotice('');
    try {
      const payload = {
        negotiation_status: negotiationStatus,
        negotiation_memo: negotiationMemo,
      };
      if (isShippingUnlocked) {
        payload.tracking_carrier = trackingNumber.trim() ? trackingCarrier : '';
        payload.tracking_number = trackingNumber;
        payload.shipping_status = shippingStatus;
        payload.shipped_at = shippedAt;
        payload.delivered_at = deliveredAt;
        payload.due_date = dueDate;
      }
      const res = await campaignsApi.updateOperations(detail.id, payload);
      setShippingStatus(res.shipping_status || 'NOT_SHIPPED');
      setDeliveredAt(res.delivered_at || '');
      setDueDate(res.due_date || '');
      setTrackingNumber(res.tracking_number || '');
      setNotice('섭외·배송·일정 정보가 저장되었습니다.');
      if (onSynced) {
        onSynced({
          negotiation_status: res.negotiation_status,
          negotiation_memo: res.negotiation_memo,
          tracking_carrier: res.tracking_carrier,
          tracking_number: res.tracking_number,
          shipping_status: res.shipping_status,
          shipped_at: res.shipped_at,
          delivered_at: res.delivered_at,
          due_date: res.due_date,
        });
      }
    } catch (err) {
      setNotice(err.response?.data?.detail || '저장 중 오류가 발생했습니다.');
    } finally {
      setSaving(false);
    }
  };

  const naverTrackingUrl =
    trackingCarrier && trackingNumber.trim()
      ? `https://search.naver.com/search.naver?query=${encodeURIComponent(`${trackingCarrier} ${trackingNumber.trim()}`)}`
      : null;

  const dDay = computeDDay(dueDate);

  return (
    <form onSubmit={handleSave} className="grid grid-cols-1 lg:grid-cols-12 gap-6">
      {/* Left: 섭외 협상 상태 & 메모 */}
      <div className="lg:col-span-6 bg-white rounded-2xl border border-slate-200/80 p-6 space-y-5">
        <div className="flex items-center gap-2">
          <MessageSquare className="w-4 h-4 text-brand-sky" />
          <h2 className="text-base font-bold text-brand-navy">섭외 상태 및 협상 메모</h2>
        </div>

        <div>
          <label className="block text-xs font-semibold text-slate-600 mb-2">현재 섭외 진행 단계</label>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {NEGOTIATION_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setNegotiationStatus(opt.id)}
                className={`py-2 px-3 rounded-xl text-xs font-bold border transition ${
                  negotiationStatus === opt.id
                    ? 'bg-brand-navy text-white border-brand-navy shadow-xs'
                    : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div>
          <label className="block text-xs font-semibold text-slate-600 mb-1.5">
            협상 히스토리 / 조건 메모
          </label>
          <textarea
            rows={5}
            value={negotiationMemo}
            onChange={(e) => setNegotiationMemo(e.target.value)}
            placeholder="예: 원고료 10만원 협의, 본품 2종 + 여행용 키트 추가 발송 조건으로 릴스 1건 확정"
            className="w-full rounded-xl border border-slate-200 bg-slate-50/40 focus:bg-white p-3.5 text-sm text-brand-navy placeholder:text-slate-400 focus:outline-none focus:border-brand-sky transition"
          />
        </div>
      </div>

      {/* Right: 배송 추적 & 유동 일정 (섭외 확정 시에만 잠금 해제) */}
      <div className="lg:col-span-6 bg-white rounded-2xl border border-slate-200/80 p-6 space-y-5">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Truck className="w-4 h-4 text-brand-mint" />
            <h2 className="text-base font-bold text-brand-navy">제품 배송 &amp; 업로드 일정</h2>
            <ShippingStatusBadge status={shippingStatus} deliveredAt={deliveredAt} />
          </div>
          {dDay && <DueDateBadge dueDate={dueDate} isHumanConfirmed={detail.is_human_confirmed} />}
        </div>

        {!isShippingUnlocked && (
          <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-800 flex items-start gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
            <span>
              <strong>섭외 확정</strong> 상태가 되어야 배송 정보를 입력할 수 있습니다.
              좌측에서 인플루언서 수락·주소 확인 후 <strong>[섭외확정]</strong>을 선택해 주세요.
            </span>
          </div>
        )}

        <fieldset disabled={!isShippingUnlocked} className={`space-y-4 ${!isShippingUnlocked ? 'opacity-50 pointer-events-none select-none' : ''}`}>
          {/* 배송 상태 선택 (발송 전 / 배송중 / 배송완료) */}
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1.5">배송 진행 상태</label>
            <div className="grid grid-cols-3 gap-2">
              {[
                { id: 'NOT_SHIPPED', label: '발송 전' },
                { id: 'SHIPPED', label: '🚚 배송중' },
                { id: 'DELIVERED', label: '📦 배송완료' },
              ].map((st) => (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => handleShippingStatusChange(st.id)}
                  className={`py-2 px-2.5 rounded-xl border text-xs font-bold transition ${
                    shippingStatus === st.id
                      ? 'bg-brand-navy text-white border-brand-navy shadow-xs'
                      : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  {st.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-5 gap-3">
            <div className="sm:col-span-2">
              <label className="block text-xs font-semibold text-slate-600 mb-1.5">택배사</label>
              <select
                value={trackingCarrier}
                onChange={(e) => setTrackingCarrier(e.target.value)}
                className="w-full px-3 py-2.5 text-xs font-semibold rounded-xl border border-slate-200 bg-white text-brand-navy focus:outline-none focus:border-brand-sky"
              >
                <option value="">택배사 선택</option>
                {CARRIER_OPTIONS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
            <div className="sm:col-span-3">
              <label className="block text-xs font-semibold text-slate-600 mb-1.5">운송장 번호</label>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={trackingNumber}
                  onChange={(e) => setTrackingNumber(e.target.value)}
                  placeholder="숫자만 입력 (예: 123456789012)"
                  className="flex-1 px-3 py-2.5 text-xs rounded-xl border border-slate-200 focus:outline-none focus:border-brand-sky"
                />
                {naverTrackingUrl && (
                  <a
                    href={naverTrackingUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="px-3 py-2.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 border border-emerald-200 text-emerald-700 text-xs font-bold inline-flex items-center gap-1 whitespace-nowrap shrink-0 transition"
                  >
                    네이버 조회 <ExternalLink className="w-3 h-3" />
                  </a>
                )}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2 border-t border-slate-100">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1.5 flex items-center gap-1">
                <Calendar className="w-3.5 h-3.5 text-slate-400" /> 발송일
              </label>
              <input
                type="date"
                value={shippedAt}
                onChange={(e) => handleShippedAtChange(e.target.value)}
                className="w-full px-3 py-2.5 text-xs rounded-xl border border-slate-200 focus:outline-none focus:border-brand-sky"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1.5">배송완료일</label>
              <input
                type="date"
                value={deliveredAt}
                onChange={(e) => handleDeliveredAtChange(e.target.value)}
                className="w-full px-3 py-2.5 text-xs rounded-xl border border-slate-200 focus:outline-none focus:border-brand-sky"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1.5">
                업로드 마감일 (+7일)
              </label>
              <input
                type="date"
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
                className="w-full px-3 py-2.5 text-xs rounded-xl border border-slate-200 focus:outline-none focus:border-brand-sky"
              />
            </div>
          </div>
        </fieldset>

        <div className="pt-2 flex items-center justify-between gap-3">
          <span className="text-xs font-semibold text-emerald-700">{notice}</span>
          <button
            type="submit"
            disabled={saving}
            className="px-5 py-2.5 rounded-xl bg-brand-navy hover:bg-slate-800 text-white text-xs font-bold inline-flex items-center gap-1.5 transition disabled:opacity-50"
          >
            {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
            {saving ? '저장 중...' : '섭외·배송 정보 저장'}
          </button>
        </div>
      </div>
    </form>
  );
}

export function FulfillmentTabPanel({ detail, onSynced }) {
  const [postUrl, setPostUrl] = useState(detail.submitted_post_url || '');
  const [manualCaption, setManualCaption] = useState('');
  const [checking, setChecking] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [report, setReport] = useState(detail.fulfillment_report || null);
  const [isConfirmed, setIsConfirmed] = useState(Boolean(detail.is_human_confirmed));
  const [revisionText, setRevisionText] = useState(detail.fulfillment_report?.revision_dm_draft || '');
  const [copied, setCopied] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    setPostUrl(detail.submitted_post_url || '');
    setReport(detail.fulfillment_report || null);
    setIsConfirmed(Boolean(detail.is_human_confirmed));
    setRevisionText(detail.fulfillment_report?.revision_dm_draft || '');
  }, [detail.id, detail.submitted_post_url, detail.fulfillment_report, detail.is_human_confirmed]);

  const handleRunCheck = async (e) => {
    e.preventDefault();
    if (!postUrl.trim() && !manualCaption.trim()) {
      setErrorMsg('검수할 게시물 URL 또는 캡션 본문을 입력해 주세요.');
      return;
    }
    setChecking(true);
    setErrorMsg('');
    try {
      const res = await campaignsApi.checkFulfillment(detail.id, {
        submitted_post_url: postUrl.trim() || null,
        manual_caption: manualCaption.trim() || null,
      });
      setReport(res.report);
      setRevisionText(res.report?.revision_dm_draft || '');
      if (onSynced) {
        onSynced({
          submitted_post_url: res.submitted_post_url,
          fulfillment_report: res.report,
        });
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || 'AI 사후 콘텐츠 검수 중 오류가 발생했습니다.');
    } finally {
      setChecking(false);
    }
  };

  const handleToggleConfirm = async () => {
    setConfirming(true);
    try {
      const next = !isConfirmed;
      const res = await campaignsApi.confirmFulfillment(detail.id, next);
      setIsConfirmed(Boolean(res.is_human_confirmed));
      if (onSynced) {
        onSynced({ is_human_confirmed: Boolean(res.is_human_confirmed) });
      }
    } catch (err) {
      alert(err.response?.data?.detail || '최종 승인 상태 변경 중 오류가 발생했습니다.');
    } finally {
      setConfirming(false);
    }
  };

  const handleCopyRevision = async () => {
    if (!revisionText) return;
    try {
      await navigator.clipboard.writeText(revisionText);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = revisionText;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      ta.remove();
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const overallBadge = (st) => {
    if (st === 'PASS') return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    if (st === 'FAIL') return 'bg-rose-50 text-rose-700 border-rose-200';
    return 'bg-amber-50 text-amber-700 border-amber-200';
  };

  return (
    <div className="space-y-6">
      {/* Input Card */}
      <form onSubmit={handleRunCheck} className="bg-white rounded-2xl border border-slate-200/80 p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-brand-navy flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-brand-sky" />
              업로드 게시물 AI 사후 검수
            </h2>
            <p className="text-xs text-slate-400 mt-0.5">
              인플루언서가 올린 최종 피드/릴스 URL을 입력하면 5대 가이드라인·공정위 표기·마케팅 퀄리티(3초룰/PAS/CTA)를 자동 검수합니다.
            </p>
          </div>
          <button
            type="button"
            disabled={confirming}
            onClick={handleToggleConfirm}
            className={`px-4 py-2 rounded-xl text-xs font-bold inline-flex items-center gap-1.5 transition border ${
              isConfirmed
                ? 'bg-emerald-600 text-white border-emerald-600 hover:bg-emerald-700'
                : 'bg-white text-brand-navy border-slate-300 hover:bg-slate-50'
            }`}
          >
            {confirming ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <CheckCircle2 className="w-3.5 h-3.5" />
            )}
            {isConfirmed ? '최종 검수 승인 완료됨 (취소)' : '마케터 최종 검수 승인 확정'}
          </button>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
          <div className="lg:col-span-9">
            <label className="block text-xs font-semibold text-slate-600 mb-1">업로드된 인스타 게시물 URL</label>
            <input
              type="url"
              value={postUrl}
              onChange={(e) => setPostUrl(e.target.value)}
              placeholder="https://www.instagram.com/reel/... 또는 /p/..."
              className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 focus:outline-none focus:border-brand-sky"
            />
          </div>
          <div className="lg:col-span-3 flex items-end">
            <button
              type="submit"
              disabled={checking}
              className="w-full py-2.5 px-4 rounded-xl bg-brand-sky hover:bg-sky-600 text-white text-xs font-bold inline-flex items-center justify-center gap-1.5 transition disabled:opacity-50"
            >
              {checking ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" /> AI 검수 중...
                </>
              ) : (
                <>
                  <Sparkles className="w-3.5 h-3.5" /> AI 가이드라인 검수 실행
                </>
              )}
            </button>
          </div>
        </div>

        <div>
          <label className="block text-[11px] font-semibold text-slate-500 mb-1">
            게시물 캡션 붙여넣기 (선택 — 인스타 접근 제한 시 캡션을 함께 넣으면 100% 정확하게 검수됩니다)
          </label>
          <textarea
            rows={2}
            value={manualCaption}
            onChange={(e) => setManualCaption(e.target.value)}
            placeholder="예: #협찬 민감한 피부에도 순한 시카 수분 앰플 후기..."
            className="w-full px-3.5 py-2 text-xs rounded-xl border border-slate-200 bg-slate-50/40 focus:bg-white focus:outline-none focus:border-brand-sky"
          />
        </div>

        {errorMsg && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700">
            {errorMsg}
          </div>
        )}
      </form>

      {/* Report Result */}
      {report && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          {/* Left: Compliance Checklist (7) */}
          <div className="lg:col-span-7 bg-white rounded-2xl border border-slate-200/80 p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-brand-navy">가이드라인 &amp; 공정위 표기 이행 체크리스트</h3>
              <span className={`px-2.5 py-1 rounded-lg text-xs font-bold border ${overallBadge(report.overall_status)}`}>
                {report.overall_status === 'PASS'
                  ? '✅ 이행 통과 (PASS)'
                  : report.overall_status === 'FAIL'
                  ? '❌ 미이행 (FAIL)'
                  : '⚠️ 보완 필요 (REVISION)'}
              </span>
            </div>

            <div className="divide-y divide-slate-100 border border-slate-200/70 rounded-xl overflow-hidden">
              {(report.compliance_items || []).map((item, idx) => (
                <div key={idx} className="p-3.5 flex items-start gap-3 bg-white">
                  {item.is_passed ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
                  ) : (
                    <XCircle className="w-4 h-4 text-rose-500 shrink-0 mt-0.5" />
                  )}
                  <div className="min-w-0">
                    <div className="text-xs font-bold text-brand-navy">{item.rule_name}</div>
                    <p className="text-[11px] text-slate-500 mt-0.5 leading-relaxed">{item.evidence}</p>
                  </div>
                </div>
              ))}
            </div>

            {/* Revision / Thank-you DM Draft */}
            <div className="pt-2 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-brand-navy">
                  {report.overall_status === 'PASS' ? '감사 완료 멘트 초안' : '수정 요청 DM 초안'}
                </span>
                <button
                  type="button"
                  onClick={handleCopyRevision}
                  className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-[11px] font-semibold text-brand-navy inline-flex items-center gap-1"
                >
                  {copied ? <Check className="w-3 h-3 text-emerald-600" /> : <Copy className="w-3 h-3" />}
                  {copied ? '복사되었습니다!' : '멘트 복사'}
                </button>
              </div>
              <textarea
                rows={3}
                value={revisionText}
                onChange={(e) => setRevisionText(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-slate-50/50 p-3 text-xs text-slate-700 leading-relaxed focus:outline-none focus:border-brand-sky"
              />
            </div>
          </div>

          {/* Right: Marketing Quality Framework (5) */}
          <div className="lg:col-span-5 bg-white rounded-2xl border border-slate-200/80 p-6 space-y-5">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-brand-navy">마케팅 퀄리티 프레임워크</h3>
              <div className="flex items-center gap-1.5">
                <span className="text-[11px] text-slate-400">재협찬 등급</span>
                <span className="w-8 h-8 rounded-xl bg-brand-navy text-white text-sm font-extrabold flex items-center justify-center">
                  {report.quality?.re_collaboration_grade || 'B'}
                </span>
              </div>
            </div>

            <div className="space-y-3.5">
              {[
                { label: '3초 룰 (첫 컷 시인성·후킹)', score: report.quality?.hook_3sec_score ?? 0 },
                { label: 'PAS 법칙 (고민-공감-해결 스토리)', score: report.quality?.pas_story_score ?? 0 },
                { label: 'CTA (구매·저장·댓글 유도력)', score: report.quality?.cta_conversion_score ?? 0 },
              ].map((m) => (
                <div key={m.label}>
                  <div className="flex items-center justify-between text-xs mb-1">
                    <span className="font-semibold text-slate-600">{m.label}</span>
                    <span className="font-extrabold text-brand-navy">{m.score}점</span>
                  </div>
                  <div className="w-full h-2 rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-brand-sky transition-all duration-500"
                      style={{ width: `${Math.min(100, Math.max(0, m.score))}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>

            {report.quality?.marketing_comment && (
              <div className="p-3.5 rounded-xl bg-sky-50/70 border border-sky-100 text-xs text-brand-navy leading-relaxed">
                <div className="text-[10px] font-bold text-brand-sky mb-1">팀장 보고용 1줄 총평</div>
                {report.quality.marketing_comment}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
