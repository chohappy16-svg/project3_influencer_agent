/**
 * [InfluenceOps] CampaignCreatePage.jsx
 * ==============================================================================
 * 신규 협찬 캠페인 생성 화면
 *
 * 주요 기능:
 *   1. 캠페인 기본 정보: 캠페인명, 홍보 대상 제품명, 단일 제품 링크 URL, 기간(시작/종료일)
 *   2. 희망 콘텐츠 포맷 선택: ✨ 자유/혼합 | 📷 이미지 피드 협찬 | 🎬 릴스(숏폼) 협찬
 *   3. 5대 핵심 가이드라인 설정: 타깃 고객, 콘텐츠 무드, 핵심 메시지, 필수 조건, 제외 조건
 *   4. 협찬 컨셉 복사(template) 연동: 기존 캠페인의 제품 및 5대 가이드라인 사전 채우기
 * ==============================================================================
 */

import React, { useState, useEffect } from 'react';
import { Check, ArrowRight, Loader2, AlertCircle, Copy, Link2, Sparkles } from 'lucide-react';
import { campaignsApi } from '../api/client';

function formatDateInput(dateObj) {
  return dateObj.toISOString().split('T')[0];
}

function parseAppealLines(appealText) {
  const lines = (appealText || '').split('\n');
  const extract = (idx, prefix, fallback) => {
    const found = lines[idx];
    if (!found) return fallback;
    return found.replace(new RegExp(`^\\d+\\.\\s*${prefix}:?\\s*`), '').trim() || fallback;
  };
  return {
    g1: extract(0, '타깃 고객', ''),
    g2: extract(1, '콘텐츠 무드', ''),
    g3: extract(2, '핵심 메시지', ''),
    g4: extract(3, '필수 조건', ''),
    g5: extract(4, '제외 조건', ''),
  };
}

export default function CampaignCreatePage({ user, template, onBack, onCreated }) {
  const today = new Date();
  const defaultEnd = new Date(today.getTime() + 30 * 24 * 60 * 60 * 1000);

  const [title, setTitle] = useState(
    template ? `[복사] ${template.title}` : ''
  );
  const [productName, setProductName] = useState(
    template?.product_name || ''
  );
  const [productUrl, setProductUrl] = useState(template?.product_url || '');
  const [channel, setChannel] = useState('인스타그램');
  const [preferredFormat, setPreferredFormat] = useState(template?.preferred_format || 'MIXED');
  const [aiCreatorPolicy, setAiCreatorPolicy] = useState(
    template?.ai_creator_policy || 'EXCLUDE_AI_CREATOR'
  );
  const [startDate, setStartDate] = useState(formatDateInput(today));
  const [endDate, setEndDate] = useState(formatDateInput(defaultEnd));

  const parsed = parseAppealLines(template?.campaign_appeal);
  const [g1, setG1] = useState(template ? parsed.g1 : '');
  const [g2, setG2] = useState(template ? parsed.g2 : '');
  const [g3, setG3] = useState(template ? parsed.g3 : '');
  const [g4, setG4] = useState(template ? parsed.g4 : '');
  const [g5, setG5] = useState(template ? parsed.g5 : '');

  useEffect(() => {
    if (template) {
      setTitle(`[복사] ${template.title}`);
      setProductName(template.product_name || '');
      setProductUrl(template.product_url || '');
      setPreferredFormat(template.preferred_format || 'MIXED');
      setAiCreatorPolicy(template.ai_creator_policy || 'EXCLUDE_AI_CREATOR');
      const p = parseAppealLines(template.campaign_appeal);
      setG1(p.g1);
      setG2(p.g2);
      setG3(p.g3);
      setG4(p.g4);
      setG5(p.g5);
    }
  }, [template]);

  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [parsingUrl, setParsingUrl] = useState(false);
  const [urlNotice, setUrlNotice] = useState('');
  const [productImageUrl, setProductImageUrl] = useState(template?.product_image_url || '');
  const [productDescription, setProductDescription] = useState('');
  const [campaignBrief, setCampaignBrief] = useState('');
  const [generatingGuidelines, setGeneratingGuidelines] = useState(false);
  const [guidelineNotice, setGuidelineNotice] = useState('');

  const handleAutoFillFromUrl = async (rawUrl) => {
    const targetUrl = (rawUrl ?? productUrl).trim();
    if (!targetUrl) return;
    setParsingUrl(true);
    setUrlNotice('');
    try {
      const res = await campaignsApi.parseProductUrl(targetUrl);
      if (res.product_url) setProductUrl(res.product_url);
      if (res.product_name) setProductName(res.product_name);
      if (res.suggested_title && !title.trim()) {
        setTitle(res.suggested_title);
      } else if (res.suggested_title) {
        setTitle(res.suggested_title);
      }
      if (res.product_image_url) setProductImageUrl(res.product_image_url);
      if (res.product_description) setProductDescription(res.product_description);
      setUrlNotice(res.message || '제품 정보를 자동으로 불러왔습니다.');
    } catch {
      setUrlNotice('페이지에서 정보를 자동으로 읽지 못했습니다. 제품명을 직접 입력해 주세요.');
    } finally {
      setParsingUrl(false);
    }
  };

  const handleGenerateGuidelines = async () => {
    const pName = productName.trim() || title.trim();
    if (!pName) {
      setGuidelineNotice('먼저 위에서 홍보할 제품명을 입력하거나 제품 링크를 불러와 주세요.');
      return;
    }
    setGeneratingGuidelines(true);
    setGuidelineNotice('');
    try {
      const res = await campaignsApi.generateGuidelines({
        product_name: pName,
        product_url: productUrl.trim() || null,
        product_description: productDescription.trim() || null,
        campaign_brief: campaignBrief.trim() || null,
        preferred_format: preferredFormat,
      });
      if (res.g1) setG1(res.g1);
      if (res.g2) setG2(res.g2);
      if (res.g3) setG3(res.g3);
      if (res.g4) setG4(res.g4);
      if (res.g5) setG5(res.g5);
      setGuidelineNotice(res.message || '이 제품에 맞춘 5대 가이드라인 초안을 채웠습니다.');
    } catch {
      setGuidelineNotice('가이드라인 자동 생성 중 오류가 발생했습니다. 직접 입력해 주세요.');
    } finally {
      setGeneratingGuidelines(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');
    setLoading(true);

    const appealLines = [
      g1.trim() ? `1. 타깃 고객: ${g1.trim()}` : null,
      g2.trim() ? `2. 콘텐츠 무드: ${g2.trim()}` : null,
      g3.trim() ? `3. 핵심 메시지: ${g3.trim()}` : null,
      g4.trim() ? `4. 필수 조건: ${g4.trim()}` : null,
      g5.trim() ? `5. 제외 조건: ${g5.trim()}` : null,
    ].filter(Boolean);
    const combinedAppeal =
      appealLines.length > 0
        ? appealLines.join('\n')
        : `1. 제품 중심 리뷰: ${productName || title} 실사용 장점 및 진정성 있는 후기`;

    try {
      const created = await campaignsApi.create({
        title,
        product_name: productName,
        product_url: productUrl.trim() || null,
        product_image_url: productImageUrl.trim() || null,
        preferred_format: preferredFormat,
        ai_creator_policy: aiCreatorPolicy,
        status: 'READY',
        start_date: startDate,
        end_date: endDate,
        campaign_appeal: combinedAppeal,
      });
      onCreated(created);
    } catch (err) {
      setErrorMsg(err.response?.data?.detail || '캠페인 생성 중 오류가 발생했습니다.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-brand-navy">새 캠페인 만들기</h1>
          <p className="text-sm text-slate-500 mt-1">
            제품과 5대 가이드라인으로 이번 캠페인의 분석 기준을 설정하세요.
          </p>
        </div>
        <button onClick={onBack} className="text-xs font-semibold text-slate-500 hover:text-brand-navy">
          캠페인 목록으로 돌아가기
        </button>
      </div>

      {/* Stepper */}
      <div className="bg-white rounded-2xl border border-slate-200/80 px-6 py-4 flex items-center justify-between text-xs font-semibold">
        <span className="flex items-center gap-1.5 text-brand-navy">
          <Check className="w-4 h-4 text-brand-mint" /> 브랜드 DNA 연결
        </span>
        <span className="text-slate-300">→</span>
        <span className="text-brand-sky font-bold">01 캠페인 정보</span>
        <span className="text-slate-300">→</span>
        <span className="text-slate-400">02 후보 업로드</span>
      </div>

      {template && (
        <div className="p-3.5 rounded-xl bg-sky-50 border border-sky-200 flex items-center gap-2.5 text-xs text-brand-navy">
          <Copy className="w-4 h-4 text-brand-sky shrink-0" />
          <span>
            <strong>&lsquo;{template.title}&rsquo;</strong>의 협찬 컨셉(제품·포맷·5대 가이드라인)이 복사되었습니다. 캠페인명과 기간만 확인 후 바로 생성하세요!
          </span>
        </div>
      )}

      {errorMsg && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 flex items-center gap-2 text-xs text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      <form onSubmit={handleSubmit} className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left: Form (8 cols) */}
        <div className="lg:col-span-8 bg-white rounded-2xl border border-slate-200/80 p-7 space-y-6">
          <div>
            <h2 className="text-base font-bold text-brand-navy mb-4">캠페인 기본 정보</h2>
            <div className="space-y-4">
              {/* 1번: 제품 링크 URL 붙여넣기 -> 제품명·캠페인명·썸네일 자동 채우기 (비용 0원) */}
              <div className="p-4 rounded-xl bg-sky-50/70 border border-sky-200/80 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <label className="text-xs font-bold text-brand-navy flex items-center gap-1.5">
                    <Link2 className="w-3.5 h-3.5 text-brand-sky" />
                    제품 링크 URL (붙여넣으면 제품명·캠페인명 자동 입력 ✨)
                  </label>
                  <span className="text-[10px] font-semibold text-sky-700 bg-white px-2 py-0.5 rounded-md border border-sky-200">
                    DM 하단에도 자동 첨부
                  </span>
                </div>
                <div className="flex gap-2">
                  <input
                    type="url"
                    value={productUrl}
                    onChange={(e) => setProductUrl(e.target.value)}
                    onPaste={(e) => {
                      const pasted = e.clipboardData.getData('text');
                      if (pasted && /^https?:\/\//i.test(pasted.trim())) {
                        setTimeout(() => handleAutoFillFromUrl(pasted.trim()), 80);
                      }
                    }}
                    placeholder="https://brand.com/products/cica-ampoule (링크 붙여넣기)"
                    className="flex-1 px-3.5 py-2.5 text-sm bg-white rounded-xl border border-slate-200 placeholder:text-slate-400 focus:outline-none focus:border-brand-sky"
                  />
                  <button
                    type="button"
                    disabled={parsingUrl || !productUrl.trim()}
                    onClick={() => handleAutoFillFromUrl()}
                    className="px-4 py-2.5 rounded-xl bg-brand-navy hover:bg-slate-800 text-white text-xs font-bold inline-flex items-center gap-1.5 shrink-0 transition disabled:opacity-40"
                  >
                    {parsingUrl ? (
                      <>
                        <Loader2 className="w-3.5 h-3.5 animate-spin" /> 추출 중...
                      </>
                    ) : (
                      <>
                        <Sparkles className="w-3.5 h-3.5 text-brand-sky" /> 자동 채우기
                      </>
                    )}
                  </button>
                </div>
                {urlNotice && (
                  <div className="flex items-center gap-2.5 text-[11px] text-sky-800">
                    {productImageUrl && (
                      <img
                        src={productImageUrl}
                        alt="제품 썸네일"
                        className="w-9 h-9 rounded-lg object-cover border border-sky-200 bg-white shrink-0"
                        onError={(e) => {
                          e.currentTarget.style.display = 'none';
                        }}
                      />
                    )}
                    <span>{urlNotice}</span>
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1.5">캠페인명 *</label>
                  <input
                    type="text"
                    required
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="예: 12월 저자극 시카 수분 앰플 체험단"
                    className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 placeholder:text-slate-400 focus:outline-none focus:border-brand-sky"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1.5">제공 제품 *</label>
                  <input
                    type="text"
                    required
                    value={productName}
                    onChange={(e) => setProductName(e.target.value)}
                    placeholder="예: 저자극 시카 수분 앰플 30ml"
                    className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 placeholder:text-slate-400 focus:outline-none focus:border-brand-sky"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1.5">채널</label>
                  <select
                    value={channel}
                    onChange={(e) => setChannel(e.target.value)}
                    className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 bg-white focus:outline-none focus:border-brand-sky"
                  >
                    <option value="인스타그램">인스타그램</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1.5">캠페인 시작일</label>
                  <input
                    type="date"
                    value={startDate}
                    onChange={(e) => setStartDate(e.target.value)}
                    className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 focus:outline-none focus:border-brand-sky"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1.5">캠페인 종료일</label>
                  <input
                    type="date"
                    value={endDate}
                    min={startDate}
                    onChange={(e) => setEndDate(e.target.value)}
                    className="w-full px-3.5 py-2.5 text-sm rounded-xl border border-slate-200 focus:outline-none focus:border-brand-sky"
                  />
                </div>
              </div>

              <div>
                <label className="block text-xs font-semibold text-slate-600 mb-2">
                  희망 협찬 포맷 *
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  {[
                    {
                      id: 'MIXED',
                      emoji: '✨',
                      label: '자유/혼합',
                      desc: '피드·릴스 구분 없이 최적 후보 탐색',
                    },
                    {
                      id: 'FEED',
                      emoji: '📷',
                      label: '이미지 피드 협찬',
                      desc: '사진 무드·디테일 컷 중심 (표준 단가)',
                    },
                    {
                      id: 'REELS',
                      emoji: '🎬',
                      label: '릴스(숏폼) 협찬',
                      desc: '릴스 특화 크리에이터 우대 & 릴스 단가 적용',
                    },
                  ].map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setPreferredFormat(opt.id)}
                      className={`text-left p-3.5 rounded-xl border transition ${
                        preferredFormat === opt.id
                          ? 'border-brand-sky bg-sky-50/70 ring-1 ring-brand-sky'
                          : 'border-slate-200 bg-white hover:bg-slate-50'
                      }`}
                    >
                      <div className="text-xs font-bold text-brand-navy flex items-center gap-1.5">
                        <span>{opt.emoji}</span>
                        <span>{opt.label}</span>
                      </div>
                      <div className="text-[11px] text-slate-500 mt-1 leading-snug">{opt.desc}</div>
                    </button>
                  ))}
                </div>
              </div>

              {/* AI 크리에이터 허용 정책 선택 */}
              <div className="sm:col-span-2">
                <label className="block text-xs font-semibold text-slate-600 mb-2">
                  AI 크리에이터(가상인간·AI 생성 영상) 정책
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  {[
                    {
                      id: 'EXCLUDE_AI_CREATOR',
                      emoji: '🛡️',
                      label: '실사 후기 전용 (기본)',
                      desc: '가상인간·AI 생성 영상 계정은 자동 부적합 처리 (자막·컷편집 등 보조 AI는 정상 통과)',
                    },
                    {
                      id: 'ALLOW_AI_CREATOR',
                      emoji: '🤖',
                      label: 'AI 크리에이터 허용 (정보성/콘텐츠)',
                      desc: 'AI 크리에이터도 감점 없이 정상 평가하고 카드에 정보 태그만 표시',
                    },
                  ].map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setAiCreatorPolicy(opt.id)}
                      className={`text-left p-3.5 rounded-xl border transition ${
                        aiCreatorPolicy === opt.id
                          ? 'border-brand-sky bg-sky-50/70 ring-1 ring-brand-sky'
                          : 'border-slate-200 bg-white hover:bg-slate-50'
                      }`}
                    >
                      <div className="text-xs font-bold text-brand-navy flex items-center gap-1.5">
                        <span>{opt.emoji}</span>
                        <span>{opt.label}</span>
                      </div>
                      <div className="text-[11px] text-slate-500 mt-1 leading-snug">{opt.desc}</div>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>

          <div className="pt-4 border-t border-slate-100">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
              <h2 className="text-base font-bold text-brand-navy">5대 가이드라인 (선택 수정)</h2>
            </div>
            <p className="text-xs text-slate-400 mb-3">
              제품 상세 정보와 이번 캠페인 의도를 바탕으로 AI가 맞춤 초안을 채워드려요. 필요한 항목만 고치거나 비워두셔도 됩니다.
            </p>

            {/* [UX v3 #2] 제품 페이지 + 마케터 1줄 의도 기반 AI 맞춤 가이드라인 자동 생성 */}
            <div className="mb-4 p-3.5 rounded-xl bg-sky-50/60 border border-sky-200/80 space-y-2.5">
              <div className="flex flex-col sm:flex-row gap-2">
                <input
                  type="text"
                  value={campaignBrief}
                  onChange={(e) => setCampaignBrief(e.target.value)}
                  placeholder="이번 캠페인에서 꼭 강조하고 싶은 점 1줄 (선택, 예: 20대 직장인 출근용, 발색 지속력 강조)"
                  className="flex-1 px-3 py-2 text-xs bg-white rounded-lg border border-slate-200 placeholder:text-slate-400 focus:outline-none focus:border-brand-sky"
                />
                <button
                  type="button"
                  disabled={generatingGuidelines}
                  onClick={handleGenerateGuidelines}
                  className="px-4 py-2 rounded-lg bg-brand-navy hover:bg-slate-800 text-white text-xs font-bold inline-flex items-center justify-center gap-1.5 whitespace-nowrap shrink-0 transition disabled:opacity-50"
                >
                  {generatingGuidelines ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-brand-sky" />
                  ) : (
                    <Sparkles className="w-3.5 h-3.5 text-brand-sky" />
                  )}
                  {generatingGuidelines ? '초안 생성 중...' : '이 제품 맞춤 자동 채우기'}
                </button>
              </div>
              {guidelineNotice && (
                <p className="text-[11px] font-semibold text-brand-sky">{guidelineNotice}</p>
              )}
            </div>

            <div className="space-y-3">
              {[
                {
                  num: '01',
                  label: '타깃 고객',
                  val: g1,
                  set: setG1,
                  placeholder: '예: 20~30대 직장인, 민감성 피부, 육아맘 등 주요 타깃층',
                },
                {
                  num: '02',
                  label: '콘텐츠 무드',
                  val: g2,
                  set: setG2,
                  placeholder: '예: 자연스러운 일상 톤, 깔끔한 배경, 트렌디한 감성 등',
                },
                {
                  num: '03',
                  label: '핵심 메시지',
                  val: g3,
                  set: setG3,
                  placeholder: '예: 실제 사용 전후 변화와 장점 중심의 진정성 있는 리뷰',
                },
                {
                  num: '04',
                  label: '필수 조건',
                  val: g4,
                  set: setG4,
                  placeholder: '예: 제품 패키지 정면 노출, 사용 컷 포함, 공개 계정 필수',
                },
                {
                  num: '05',
                  label: '제외 조건',
                  val: g5,
                  set: setG5,
                  placeholder: '예: 과도한 보정, 전단지형 광고 계정, 경쟁 제품 동시 노출 제외',
                },
              ].map((item) => (
                <div
                  key={item.num}
                  className="flex flex-col sm:flex-row sm:items-center gap-2 sm:gap-4 p-3 rounded-xl border border-slate-200/80 bg-slate-50/40"
                >
                  <div className="w-32 shrink-0 flex items-center gap-2 text-xs font-bold text-brand-navy">
                    <span className="text-slate-400">{item.num}</span>
                    <span>{item.label}</span>
                  </div>
                  <input
                    type="text"
                    value={item.val}
                    onChange={(e) => item.set(e.target.value)}
                    placeholder={item.placeholder}
                    className="flex-1 px-3 py-1.5 text-sm bg-white rounded-lg border border-slate-200 placeholder:text-slate-400 focus:outline-none focus:border-brand-sky"
                  />
                </div>
              ))}
            </div>
          </div>

          <div className="pt-4 flex items-center justify-between">
            <button
              type="button"
              onClick={onBack}
              className="px-5 py-2.5 rounded-xl border border-slate-200 text-sm font-semibold text-slate-600 hover:bg-slate-50"
            >
              취소
            </button>
            <button
              type="submit"
              disabled={loading}
              className="px-6 py-2.5 rounded-xl bg-brand-sky hover:bg-sky-600 text-white text-sm font-semibold flex items-center gap-2 transition disabled:opacity-60"
            >
              {loading && <Loader2 className="w-4 h-4 animate-spin" />}
              저장하고 후보 업로드 <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Right: Connected DNA Info (4 cols) */}
        <div className="lg:col-span-4 space-y-5">
          <div className="bg-white rounded-2xl border border-slate-200/80 p-6">
            <div className="text-xs font-bold text-slate-400 mb-2">연결된 브랜드 DNA</div>
            <div className="text-base font-bold text-brand-navy">{user?.company_name || '내 워크스페이스'}</div>
            <p className="text-xs text-slate-500 mt-2 leading-relaxed">
              {user?.brand_dna_summary ||
                '브랜드 DNA는 기본 기준으로 유지되고, 캠페인 가이드라인은 추가 조건으로 적용됩니다.'}
            </p>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200/80 p-6">
            <div className="text-sm font-bold text-brand-navy mb-4">분석은 이렇게 진행돼요</div>
            <div className="space-y-3 text-xs text-slate-600">
              <div className="flex items-start gap-2.5">
                <span className="font-bold text-brand-sky">01</span>
                <span>부적합 후보(광고 봇·비공개) 1차 스크리닝 (Gemini Flash)</span>
              </div>
              <div className="flex items-start gap-2.5">
                <span className="font-bold text-brand-sky">02</span>
                <span>이미지·릴스·캐러셀 3장 규격화 미디어 전처리</span>
              </div>
              <div className="flex items-start gap-2.5">
                <span className="font-bold text-brand-sky">03</span>
                <span>브랜드 매칭률과 UNKNOWN 환각 방어 판단 근거 생성 (GPT-4o)</span>
              </div>
            </div>
          </div>
        </div>
      </form>
    </div>
  );
}
