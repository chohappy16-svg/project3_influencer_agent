import React, { useState, useEffect } from 'react';
import { Download, Search, ExternalLink, RotateCcw } from 'lucide-react';
import { campaignsApi } from '../api/client';
import { NegotiationBadge, DueDateBadge } from '../components/CandidateOperationsTabs';

export default function ApprovedCandidatesPage({ user, campaigns, onSelectDetail, onDecisionUpdated }) {
  const [selectedCampId, setSelectedCampId] = useState('ALL');
  const [approvedList, setApprovedList] = useState([]);
  const [loading, setLoading] = useState(true);
  const [searchTerm, setSearchTerm] = useState('');
  const [exporting, setExporting] = useState(false);
  const [cancelingId, setCancelingId] = useState(null);

  useEffect(() => {
    const loadAllApproved = async () => {
      setLoading(true);
      try {
        const allItems = [];
        for (const c of campaigns) {
          const rows = await campaignsApi.getResults(c.id);
          rows
            .filter((r) => r.approval_state === 'APPROVED')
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

  const uniqueCampCount = new Set(approvedList.map((i) => i.campaign_id)).size;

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

  const handleCancelApproval = async (e, item) => {
    e.stopPropagation();
    setCancelingId(item.id);
    try {
      await campaignsApi.decide(item.id, 'PENDING');
      setApprovedList((prev) => prev.filter((x) => x.id !== item.id));
      if (onDecisionUpdated) onDecisionUpdated(item.id, 'PENDING');
    } catch {
      // ignore
    } finally {
      setCancelingId(null);
    }
  };

  return (
    <div className="space-y-6 pb-12">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-brand-navy">선정 후보 관리</h1>
          <p className="text-sm text-slate-500 mt-1">
            내부에서 섭외 대상으로 최종 선정한 크리에이터를 캠페인별로 모아보고 관리하세요.
          </p>
        </div>
        <button
          onClick={handleExport}
          disabled={exporting || approvedList.length === 0}
          className="px-5 py-2.5 rounded-xl bg-brand-mint hover:bg-emerald-600 text-white text-xs font-bold flex items-center gap-1.5 shadow-sm transition disabled:opacity-50"
        >
          <Download className="w-4 h-4" /> {exporting ? '생성 중...' : '선정 목록 내보내기 ↓'}
        </button>
      </div>

      {/* 3 KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white rounded-2xl border border-slate-200/80 p-5">
          <div className="text-xs font-semibold text-slate-500">전체 선정 후보</div>
          <div className="flex items-baseline gap-2.5 mt-3">
            <span className="text-3xl font-extrabold text-brand-navy">{approvedList.length}명</span>
            <span className="text-xs text-slate-400">워크스페이스 전체</span>
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200/80 p-5">
          <div className="text-xs font-semibold text-slate-500">선정 캠페인</div>
          <div className="flex items-baseline gap-2.5 mt-3">
            <span className="text-3xl font-extrabold text-brand-navy">{uniqueCampCount}개</span>
            <span className="text-xs text-slate-400">선정 후보가 있는 캠페인</span>
          </div>
        </div>
        <div className="bg-white rounded-2xl border border-slate-200/80 p-5">
          <div className="text-xs font-semibold text-slate-500">선택 필터 선정</div>
          <div className="flex items-baseline gap-2.5 mt-3">
            <span className="text-3xl font-extrabold text-brand-mint">{filtered.length}명</span>
            <span className="text-xs text-slate-400">엑셀 내보내기 대상</span>
          </div>
        </div>
      </div>

      {/* Main Mint-Accented Approved List Card */}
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
              placeholder="선정 후보 검색"
              className="w-full pl-9 pr-3 py-2 text-xs rounded-xl bg-white/15 text-white placeholder-emerald-100 border border-white/25 focus:outline-none"
            />
          </div>
        </div>

        {loading ? (
          <div className="py-16 text-center text-sm text-slate-400">선정 후보 목록을 불러오는 중...</div>
        ) : filtered.length === 0 ? (
          <div className="py-16 text-center text-sm text-slate-400">
            아직 내부 선정된 인플루언서가 없습니다. 결과 또는 비교 뷰에서 후보를 선정해 주세요.
          </div>
        ) : (
          <>
            {/* Mobile Vertical Card List (Zero Horizontal Swipe) */}
            <div className="md:hidden divide-y divide-slate-100">
              {filtered.map((item) => (
                <div
                  key={`m-${item.id}`}
                  onClick={() => onSelectDetail && onSelectDetail(item.campaign_obj, item)}
                  className="p-4 space-y-2.5 bg-white active:bg-emerald-50/40 transition cursor-pointer"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-bold text-sm text-brand-navy flex items-center gap-1.5">
                        <span className="truncate">@{item.instagram_id}</span>
                        <a
                          href={`https://www.instagram.com/${item.instagram_id}/`}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="text-slate-400 hover:text-brand-sky shrink-0"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                        </a>
                      </div>
                      <div className="text-[11px] text-slate-400 truncate mt-0.5">
                        {item.campaign_title}
                      </div>
                    </div>
                    <span className="text-base font-extrabold text-brand-mint shrink-0">
                      {item.overall_match_percentage}%
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                    <span className="px-2 py-0.5 rounded-md bg-slate-100 text-brand-navy font-semibold">
                      {item.recommended_fee}
                    </span>
                    <NegotiationBadge status={item.negotiation_status} />
                    <DueDateBadge
                      dueDate={item.due_date}
                      isHumanConfirmed={item.is_human_confirmed}
                    />
                    {(!item.negotiation_status || item.negotiation_status === 'PENDING') &&
                      !item.due_date &&
                      !item.is_human_confirmed && (
                        <span className="text-slate-400">진행 대기</span>
                      )}
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-1">
                    <span className="inline-flex px-2.5 py-1 rounded-md bg-emerald-50 text-brand-mint text-[11px] font-bold border border-emerald-200">
                      선정 완료
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={cancelingId === item.id}
                        onClick={(e) => handleCancelApproval(e, item)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-500 hover:bg-red-50 hover:text-red-600 text-[11px] font-semibold transition disabled:opacity-50"
                      >
                        <RotateCcw className="w-3 h-3" />
                        {cancelingId === item.id ? '취소 중' : '선정 취소'}
                      </button>
                      <span className="text-[11px] font-bold text-brand-sky">상세 관리 →</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>

            {/* Desktop Table View */}
            <div className="hidden md:block overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-100 text-[11px] font-bold text-slate-400 bg-slate-50/60">
                  <th className="py-3 px-6">인플루언서</th>
                  <th className="py-3 px-4">매칭률</th>
                  <th className="py-3 px-4">예상 원고료</th>
                  <th className="py-3 px-4">캠페인</th>
                  <th className="py-3 px-4">섭외 · 일정</th>
                  <th className="py-3 px-6">상태</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {filtered.map((item) => (
                  <tr
                    key={item.id}
                    onClick={() => onSelectDetail && onSelectDetail(item.campaign_obj, item)}
                    className="hover:bg-emerald-50/30 transition cursor-pointer"
                  >
                    <td className="py-4 px-6">
                      <div className="font-bold text-brand-navy flex items-center gap-1.5">
                        @{item.instagram_id}
                        <a
                          href={`https://www.instagram.com/${item.instagram_id}/`}
                          target="_blank"
                          rel="noopener noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="text-slate-400 hover:text-brand-sky"
                        >
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      </div>
                      <div className="text-[11px] text-slate-400 mt-0.5">
                        {item.full_name || item.influencer_tier}
                      </div>
                    </td>
                    <td className="py-4 px-4 font-extrabold text-brand-mint text-sm">
                      {item.overall_match_percentage}%
                    </td>
                    <td className="py-4 px-4 font-semibold text-brand-navy">
                      {item.recommended_fee}
                    </td>
                    <td className="py-4 px-4 text-slate-600">{item.campaign_title}</td>
                    <td className="py-4 px-4">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <NegotiationBadge status={item.negotiation_status} />
                        <DueDateBadge
                          dueDate={item.due_date}
                          isHumanConfirmed={item.is_human_confirmed}
                        />
                        {(!item.negotiation_status || item.negotiation_status === 'PENDING') &&
                          !item.due_date &&
                          !item.is_human_confirmed && (
                            <span className="text-[11px] text-slate-400">진행 대기</span>
                          )}
                      </div>
                    </td>
                    <td className="py-4 px-6">
                      <div className="inline-flex items-center gap-2">
                        <span className="inline-flex px-2.5 py-1 rounded-md bg-emerald-50 text-brand-mint font-bold border border-emerald-200">
                          선정 완료
                        </span>
                        <button
                          type="button"
                          disabled={cancelingId === item.id}
                          onClick={(e) => handleCancelApproval(e, item)}
                          title="선정을 취소하고 검토 대기 상태로 되돌립니다"
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-200 bg-white text-slate-500 hover:bg-red-50 hover:text-red-600 hover:border-red-200 font-semibold transition disabled:opacity-50"
                        >
                          <RotateCcw className="w-3 h-3" />
                          {cancelingId === item.id ? '취소 중' : '선정 취소'}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </>
        )}
      </div>
    </div>
  );
}
