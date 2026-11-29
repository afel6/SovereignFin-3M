// The one place ECharts is assembled: only the renderers, charts and components the page draws with.
import * as echarts from 'echarts/core';
import { BarChart, CustomChart, LineChart, PieChart, ScatterChart, TreemapChart } from 'echarts/charts';
import {
  AriaComponent, GridComponent, LegendComponent, MarkLineComponent, TitleComponent, TooltipComponent,
} from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';

echarts.use([
  SVGRenderer, LineChart, BarChart, ScatterChart, CustomChart, TreemapChart, PieChart,
  GridComponent, TitleComponent, TooltipComponent, MarkLineComponent, AriaComponent, LegendComponent,
]);

export { echarts };
