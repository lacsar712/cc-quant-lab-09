import { api } from "../api.js";

export const RulesPanel = {
  name: "RulesPanel",
  data() {
    return { rules: [], draft: {}, version: null, versions: [], caliber: "", verify: null, msg: "" };
  },
  async mounted() {
    await this.load();
  },
  template: `
  <section>
    <h2>规则键值</h2>
    <div class="stat-card" style="margin-bottom:0.75rem">
      <div class="label">现行键版（换版后口径冻结，旧口径开平拒）</div>
      <div class="num">{{ caliber }}</div>
      <div class="num" style="font-size:0.78rem" v-if="version">
        票据 {{ version.票据 }} · 切换于 {{ version.切换时间 }}
      </div>
    </div>
    <h3>键值设置（保存即换版，指纹翻新）</h3>
    <table class="data-table">
      <thead><tr><th>键</th><th>值</th><th>说明</th><th>操作</th></tr></thead>
      <tbody>
        <tr v-for="r in rules" :key="r.键">
          <td class="num">{{ r.键 }}</td>
          <td><input class="num" v-model="draft[r.键]" /></td>
          <td>{{ r.说明 }}</td>
          <td><button @click="save(r)">保存换版</button></td>
        </tr>
      </tbody>
    </table>
    <p v-if="msg" class="num" style="color:var(--green)">{{ msg }}</p>
    <h3 style="margin-top:1rem">版本册（影沉只读，新旧分册不并读）</h3>
    <table class="data-table">
      <thead><tr><th>版本</th><th>指纹</th><th>状态</th><th>票据</th><th>切换时间</th><th>说明</th></tr></thead>
      <tbody>
        <tr v-for="v in versions" :key="v.id">
          <td class="num">{{ v.版本号 }}</td>
          <td class="num">{{ v.指纹 }}</td>
          <td :class="{ 'alert-warn': v.状态==='影沉' }">{{ v.状态 === '现行' ? '现行（拦截生效）' : '影沉（只读）' }}</td>
          <td class="num">{{ v.票据 }}</td>
          <td>{{ v.切换时间 }}</td>
          <td>{{ v.说明 }}</td>
        </tr>
      </tbody>
    </table>
    <h3 style="margin-top:1rem">册簿核对</h3>
    <div class="sim-bar">
      <button @click="check">核对版本册</button>
      <span v-if="verify" :class="{ 'alert-warn': !verify.ok }" class="num">
        {{ verify.ok ? '册簿一致：现行唯一、指纹回读相符' : '册簿异常：' + (verify.problems || []).join('；') }}
      </span>
    </div>
  </section>
  `,
  methods: {
    async load() {
      const data = await api.rules();
      this.rules = data.items || [];
      this.version = data.版本 || null;
      this.caliber = data.口径 || "";
      const d = {};
      this.rules.forEach((r) => {
        d[r.键] = r.值;
      });
      this.draft = d;
      const vs = await api.ruleVersions();
      this.versions = vs.items || [];
    },
    async save(r) {
      const res = await api.saveRule(r.键, this.draft[r.键], r.说明 || "");
      this.msg = `已换版 ${res.版本号}，指纹 ${res.指纹}，下单请用新指纹`;
      await this.load();
    },
    async check() {
      this.verify = await api.verifyRules();
    },
  },
};
