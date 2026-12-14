import IsiTemplateCampaign from '@/components/IsiTemplateCampaign'

export default function CampaignBuilder() {
  return (
    <div className="p-4 pb-24 sm:p-6 md:pb-6 lg:p-8 page-wide space-y-4 sm:space-y-5">
      <header>
        <h1 className="text-2xl font-medium text-ink">Campaign Builder</h1>
        <p className="hidden sm:block text-sm text-ink-3 mt-1">
          Unggah template campaign dari Seller Center, unduh hasilnya, impor kembali ke TikTok Shop.
        </p>
      </header>

      <IsiTemplateCampaign />
    </div>
  )
}
