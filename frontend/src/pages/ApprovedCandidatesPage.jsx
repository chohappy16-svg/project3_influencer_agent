import React, { useState, useEffect } from 'react';
import {
  Download,
  Search,
  ExternalLink,
  RotateCcw,
  Mail,
  Truck,
  RefreshCw,
  CheckCircle2,
  Sparkles,
  Loader2,
} from 'lucide-react';
import { campaignsApi } from '../api/client';
import {
  NegotiationBadge,
  DueDateBadge,
  ShippingStatusBadge,
} from '../components/CandidateOperationsTabs';

export default function ApprovedCandidatesPage({
  user,
  campaigns,
  onSelectDetail,
  onDecisionUpdated,
  onCandidateUpdated,
}) {
  const [selectedCampId, setSelectedCampId] = useState('ALL');
  const [approvedList, setApprovedList] = useState([]);
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useState('');
  const [exporting, setExporting] = useState(false);
  const [cancelingId, setCancelingId] = useState(null);
  const [updatingShipId, setUpdatingShipId] = useState(null);
  const [checkingUploads, setCheckingUploads] = useState(false);
  const [uploadCheckNotice, setUploadCheckNotice] = useState('');
  const [uploadSignals, setUploadSignals] = useState({}); // { [result_id]: { detected, matched_keyword, evidence } }

  useEffect(() => {
    const loadAllApproved = async () => {
      setLoading(true);
      try {
        const allItems = [];
        for (const c of campaigns) {
          const rows = await campaignsApi.getResults(c.id);
          rows
            .filter(
              (r) =>
                r.approval_state === 'APPROVED' ||
                r.negotiation_status === 'NEGOTIATING' ||
                r.negotiation_status === 'ACCEPTED'
            )
            .forEach((r) => {
              allItems.push({ ...r, campaign_title: c.title, campaign_obj: c });
            });
        }
        setApprovedList(allItems);
      } catch {
        setApprovedList([]);
      } finally {
        setLoading(false);
      }
    };

    if (campaigns.length > 0) {
      loadAllApproved();
    } else {
      setLoading(false);
    }
  }, [campaigns]);

  const filtered = approvedList.filter((item) => {
    const matchCamp = selectedCampId === 'ALL' || String(item.campaign_id) === String(selectedCampId);
    const matchText =
      !searchTerm ||
      item.instagram_id.toLowerCase().includes(searchTerm.toLowerCase()) ||
      (item.full_name || '').toLowerCase().includes(searchTerm.toLowerCase());
    return matchCamp && matchText;
  });

  const acceptedCount = approvedList.filter((i) => i.negotiation_status === 'ACCEPTED').length;
  const deliveredCount = approvedList.filter((i) => i.shipping_status === 'DELIVERED').length;

  const handleExport = async () => {
    const targetId =
      selectedCampId !== 'ALL'
        ? Number(selectedCampId)
        : approvedList[0]?.campaign_id || campaigns[0]?.id;
    if (!targetId) return;
    setExporting(true);
    try {
      await campaignsApi.exportExcel(targetId);
    } finally {
      setExporting(false);
    }
  };

  const handleCheckUploads = async () => {
    if (checkingUploads || filtered.length === 0) return;
    setCheckingUploads(true);
    setUploadCheckNotice('');
    try {
      const targetCampIds =
        selectedCampId !== 'ALL'
          ? [Number(selectedCampId)]
          : Array.from(new Set(filtered.map((i) => i.campaign_id)));
      const nextSignals = { ...uploadSignals };
      let totalDetected = 0;
      for (const cid of targetCampIds) {
        const res = await campaignsApi.checkUploads(cid);
        (res?.signals || []).forEach((s) => {
          nextSignals[s.result_id] = s;
          if (s.detected) totalDetected += 1;
        });
      }
      setUploadSignals(nextSignals);
      setUploadCheckNotice(
        `업로드 일괄 확인 완료 · ${totalDetected}건의 업로드/태그 시그널을 확인했습니다.`
      );
    } catch {
      setUploadCheckNotice('업로드 확인 중 오류가 발생했습니다.');
    } finally {
      setCheckingUploads(false);
    }
  };

  const handleQuickMarkDelivered = async (e, item) => {
    e.stopPropagation();
    setUpdatingShipId(item.id);
    try {
      const today = new Date().toISOString().split('T')[0];
      const res = await campaignsApi.updateOperations(item.id, {
        shipping_status: 'DELIVERED',
        delivered_at: today,
      });
      const patch = {
        shipping_status: res.shipping_status,
        delivered_at: res.delivered_at,
        due_date: res.due_date,
      };
      setApprovedList((prev) =>
        prev.map((x) => (x.id === item.id ? { ...x, ...patch } : x))
      );
      if (onCandidateUpdated) onCandidateUpdated(item.id, patch);
    } catch {
      // ignore
    } finally {
      setUpdatingShipId(null);
    }
  };

  const handleCancelApproval = async (e, item) => {
    e.stopPropagation();
    setCancelingId(item.id);
    try {
      await Promise.all([
        campaignsApi.decide(item.id, 'PENDING'),
        campaignsApi.updateOperations(item.id, { negotiation_status: 'PENDING' }),
      ]);
      setApprovedList((prev) => prev.filter((x) => x.id !== item.id));
      if (onDecisionUpdated) onDecisionUpdated(item.id, 'PENDING');
      if (onCandidateUpdated) {
        onCandidateUpdated(item.id, { approval_state: 'PENDING', negotiation_status: 'PENDING' });
      }
    } catch {
      // ignore
    } finally {
      setCancelingId(null);
    }
  };

  const renderUploadCell = (item) => {
    const sig = uploadSignals[item.id];
    if (item.is_human_confirmed) {
      return (
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 text-[11px] font-bold">
          <CheckCircle2 className="w-3 h-3" /> 검수 완료
        </span>
      );
    }
    if (item.submitted_post_url) {
      return (
        <a
          href={item.submitted_post_url}
          target="_blank"
          rel="noopener noreferrer"
          onClick={(e) => e.stopPropagation()}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-sky-50 text-brand-sky border border-sky-200 text-[11px] font-bold hover:bg-sky-100"
        >
          게시물 등록됨 <ExternalLink className="w-3 h-3" />
        </a>
      );
    }
    if (sig?.detected) {
      return (
        <span
          title={sig.evidence || ''}
          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-amber-50 text-amber-800 border border-amber-300 text-[11px] font-bold"
        >
          <Sparkles className="w-3 h-3 text-amber-600" /> 업로드 감지 ({sig.matched_keyword})
        </span>
      );
    }
    return (
      <div className="flex flex-wrap items-center gap-1">
        <DueDateBadge dueDate={item.due_date} isHumanConfirmed={item.is_human_confirmed} />
        {!item.due_date && <span className="text-[11px] text-slate-400">업로드 대기</span>}
      </div>
    );
  };

  return (
    <div className="space-y-6 pb-12">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-brand-navy">진행 후보 운영 허브</h1>
          <p className="text-sm text-slate-500 mt-1">
            DM 발송·섭외 확정·배송현황·업로드 여부를 한 화면에서 실시간으로 추적하고 관리하세요.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={handleCheckUploads}
            disabled={checkingUploads || filtered.length === 0}
            className="px-4 py-2.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-brand-navy text-xs font-bold inline-flex items-center gap-1.5 shadow-xs transition disabled:opacity-50"
          >
            {checkingUploads ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin text-brand-sky" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5 text-brand-sky" />
            )}
            {checkingUploads ? '피드 확인 중...' : '업로드 일괄 확인'}
          </button>
          <button
            onClick={handleExport}
            disabled={exporting || approvedList.length === 0}
            className="px-5 py-2.5 rounded-xl bg-brand-mint hover:bg-emerald-600 text-white text-xs font-bold flex items-center gap-1.5 shadow-sm transition disabled:opacity-50"
          >
            <Download className="w-4 h-4" /> {exporting ? '생성 중...' : '목록 내보내기 ↓'}
          </button>
        </div>
      </div>

      {uploadCheckNotice && (
        <div className="px-4 py-3 rounded-xl bg-sky-50 border border-sky-200 text-xs font-semibold text-brand-navy flex items-center justify-between gap-2">
          <span>{uploadCheckNotice}</span>
          <button
            type="button"
            onClick={() => setUploadCheckNotice('')}
            className="text-slate-400 hover:text-slate-600 text-xs"
          >
            닫기
          </button>
        </div>
      )}

      {/* 3 KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200/80 p-5">
          <div className="text-xs font-semibold text-slate-500">전체 진행 후보</div>
          <div className="flex items-baseline gap-2.5 mt-3">
            <span className="text-3xl font-extrabold text-brand-navy">{approvedList.length}명</span>
            <span className="text-xs text-slate-400">DM 발송 · 조율 · 확정</span>
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200/80 p-5">
          <div className="text-xs font-semibold text-slate-500">섭외 확정</div>
          <div className="flex items-baseline gap-2.5 mt-3">
            <span className="text-3xl font-extrabold text-brand-mint">{acceptedCount}명</span>
            <span className="text-xs text-slate-400">배송 진행 대상</span>
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200/80 p-5">
          <div className="text-xs font-semibold text-slate-500">배송 완료</div>
          <div className="flex items-baseline gap-2.5 mt-3">
            <span className="text-3xl font-extrabold text-brand-sky">{deliveredCount}명</span>
            <span className="text-xs text-slate-400">업로드 대기 · 검수 대상</span>
          </div>
        </div>
      </div>

      {/* Main Mint-Accented Active Hub Card */}
      <div className="rounded-2xl overflow-hidden border border-emerald-200 bg-white shadow-sm">
        <div className="bg-brand-mint px-6 py-4 flex flex-wrap items-center justify-between gap-4">
          <select
            value={selectedCampId}
            onChange={(e) => setSelectedCampId(e.target.value)}
            className="px-3.5 py-2 rounded-xl bg-white/15 text-white text-xs font-bold border border-white/25 focus:outline-none"
          >
            <option value="ALL" className="text-brand-navy">
              전체 캠페인 보기
            </option>
            {campaigns.map((c) => (
              <option key={c.id} value={c.id} className="text-brand-navy">
                {c.title}
              </option>
            ))}
          </select>

          <div className="relative w-full sm:w-64">
            <Search className="w-4 h-4 text-emerald-100 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="진행 후보 검색"
              className="w-full pl-9 pr-3 py-2 text-xs rounded-xl bg-white/15 text-white placeholder-emerald-100 border border-white/25 focus:outline-none"
            />
          </div>
        </div>

        {loading ? (
          <div className="py-16 text-center text-sm text-slate-400">진행 후보 목록을 불러오는 중...</div>
        ) : filtered.length === 0 ? (
          <div className="py-16 text-center text-sm text-slate-400">
            진행 중인 후보가 없습니다. 분석 결과에서 일괄 DM을 보내거나 후보를 선정해 주세요.
          </div>
        ) : (
          <>
            {/* Mobile Vertical Card List */}
            <div className="md:hidden divide-y divide-slate-100">
              {filtered.map((item) => {
                const igDmUrl = `https://ig.me/m/${item.instagram_id}`;
                const naverUrl =
                  item.tracking_carrier && item.tracking_number
                    ? `https://search.naver.com/search.naver?query=${encodeURIComponent(
                        `${item.tracking_carrier} ${item.tracking_number}`
                      )}`
                    : '';
                return (
                  <div
                    key={`m-${item.id}`}
                    onClick={() => onSelectDetail && onSelectDetail(item.campaign_obj, item)}
                    className="p-4 space-y-3 bg-white active:bg-emerald-50/40 transition cursor-pointer"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="font-bold text-sm text-brand-navy truncate">
                          @{item.instagram_id}
                        </div>
                        <div className="text-[11px] text-slate-400 truncate mt-0.5">
                          {item.campaign_title} · {item.recommended_fee}
                        </div>
                      </div>
                      <span className="text-base font-extrabold text-brand-mint shrink-0">
                        {item.overall_match_percentage}%
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <NegotiationBadge status={item.negotiation_status} />
                      <ShippingStatusBadge
                        status={item.shipping_status}
                        deliveredAt={item.delivered_at}
                      />
                      {renderUploadCell(item)}
                    </div>

                    <div
                      className="flex flex-wrap items-center justify-between gap-2 pt-1"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="flex items-center gap-1.5">
                        <a
                          href={igDmUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200 text-[11px] font-bold"
                        >
                          <Mail className="w-3 h-3" /> DM 대화방 ↗
                        </a>
                        {naverUrl && (
                          <a
                            href={naverUrl}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-sky-50 text-brand-sky border border-sky-200 text-[11px] font-bold"
                          >
                            <Truck className="w-3 h-3" /> 배송조회
                          </a>
                        )}
                        {item.negotiation_status === 'ACCEPTED' &&
                          item.shipping_status !== 'DELIVERED' && (
                            <button
                              type="button"
                              disabled={updatingShipId === item.id}
                              onClick={(e) => handleQuickMarkDelivered(e, item)}
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-brand-navy text-white text-[11px] font-bold disabled:opacity-50"
                            >
                              배송완료 처리
                            </button>
                          )}
                      </div>
                      <button
                        type="button"
                        disabled={cancelingId === item.id}
                        onClick={(e) => handleCancelApproval(e, item)}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 text-slate-400 hover:text-red-600 text-[11px] font-semibold"
                      >
                        <RotateCcw className="w-3 h-3" /> 제외
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>

            {/* Desktop Operations Hub Table */}
            <div className="hidden md:block overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-slate-100 text-[11px] font-bold text-slate-400 bg-slate-50/60">
                    <th className="py-3 px-5">인플루언서 · 캠페인</th>
                    <th className="py-3 px-4">DM · 협상 현황</th>
                    <th className="py-3 px-4">배송 현황</th>
                    <th className="py-3 px-4">업로드 여부</th>
                    <th className="py-3 px-5 text-right">관리</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {filtered.map((item) => {
                    const igDmUrl = `https://ig.me/m/${item.instagram_id}`;
                    const naverUrl =
                      item.tracking_carrier && item.tracking_number
                        ? `https://search.naver.com/search.naver?query=${encodeURIComponent(
                            `${item.tracking_carrier} ${item.tracking_number}`
                          )}`
                        : '';
                    return (
                      <tr
                        key={item.id}
                        onClick={() => onSelectDetail && onSelectDetail(item.campaign_obj, item)}
                        className="hover:bg-emerald-50/30 transition cursor-pointer"
                      >
                        <td className="py-4 px-5">
                          <div className="font-bold text-brand-navy flex items-center gap-1.5">
                            @{item.instagram_id}
                            <span className="text-brand-mint font-extrabold text-xs">
                              {item.overall_match_percentage}%
                            </span>
                          </div>
                          <div className="text-[11px] text-slate-400 mt-0.5">
                            {item.campaign_title} · {item.recommended_fee}
                          </div>
                        </td>

                        {/* DM & Negotiation Status */}
                        <td className="py-4 px-4" onClick={(e) => e.stopPropagation()}>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <NegotiationBadge status={item.negotiation_status} />
                            <a
                              href={igDmUrl}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-50 hover:bg-emerald-600 text-emerald-700 hover:text-white border border-emerald-200 text-[11px] font-bold transition"
                              title="인스타그램 DM 대화창으로 바로 이동"
                            >
                              <Mail className="w-3 h-3" /> DM 대화방 <ExternalLink className="w-2.5 h-2.5" />
                            </a>
                          </div>
                        </td>

                        {/* Shipping Status + Quick Delivered Button */}
                        <td className="py-4 px-4" onClick={(e) => e.stopPropagation()}>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <ShippingStatusBadge
                              status={item.shipping_status}
                              deliveredAt={item.delivered_at}
                            />
                            {naverUrl && (
                              <a
                                href={naverUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-sky-50 hover:bg-sky-100 text-brand-sky border border-sky-200 text-[10px] font-bold"
                              >
                                조회 <ExternalLink className="w-2.5 h-2.5" />
                              </a>
                            )}
                            {item.negotiation_status === 'ACCEPTED' &&
                              item.shipping_status !== 'DELIVERED' && (
                                <button
                                  type="button"
                                  disabled={updatingShipId === item.id}
                                  onClick={(e) => handleQuickMarkDelivered(e, item)}
                                  className="px-2 py-0.5 rounded-md bg-brand-navy hover:bg-slate-800 text-white text-[10px] font-bold transition disabled:opacity-50"
                                >
                                  {updatingShipId === item.id ? '저장 중' : '배송완료 처리'}
                                </button>
                              )}
                          </div>
                        </td>

                        {/* Upload Detection Status */}
                        <td className="py-4 px-4">{renderUploadCell(item)}</td>

                        {/* Manage */}
                        <td className="py-4 px-5 text-right" onClick={(e) => e.stopPropagation()}>
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => onSelectDetail && onSelectDetail(item.campaign_obj, item)}
                              className="px-2.5 py-1 rounded-md bg-slate-100 hover:bg-brand-navy hover:text-white text-brand-navy font-bold text-[11px] transition"
                            >
                              상세 · 검수
                            </button>
                            <button
                              type="button"
                              disabled={cancelingId === item.id}
                              onClick={(e) => handleCancelApproval(e, item)}
                              title="진행 후보에서 제외하고 검토 대기로 되돌립니다"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-md border border-slate-200 bg-white text-slate-400 hover:bg-red-50 hover:text-red-600 hover:border-red-200 font-semibold transition disabled:opacity-50"
                            >
                              <RotateCcw className="w-3 h-3" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
