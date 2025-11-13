#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FITS图像检测工具
用于检测天文FITS图像文件的问题
"""

import os
import sys
from pathlib import Path
from typing import List, Dict, Tuple
import argparse
from datetime import datetime
import configparser
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

try:
    from astropy.io import fits
    import numpy as np
except ImportError:
    print("错误: 需要安装 astropy 库")
    print("请运行: pip install astropy numpy")
    sys.exit(1)


class FITSChecker:
    """FITS文件检查器"""

    def __init__(self, root_dir: str = r"F:\template", config_file: str = None,
                 use_outlier_detection: bool = True, outlier_iqr_factor: float = 1.5,
                 num_threads: int = 4):
        """
        初始化检查器

        Args:
            root_dir: 要检查的根目录，默认为 F:\template
            config_file: 配置文件路径
            use_outlier_detection: 是否使用离群值检测，默认True
            outlier_iqr_factor: IQR倍数，默认1.5（标准离群值检测）
            num_threads: 线程数，默认4
        """
        self.root_dir = Path(root_dir)
        self.problems = []
        self.config = self._load_config(config_file)

        # FOV离群值检测设置
        self.use_outlier_detection = use_outlier_detection
        self.outlier_iqr_factor = outlier_iqr_factor

        if self.config.has_option('FOV', 'use_outlier_detection'):
            self.use_outlier_detection = self.config.getboolean('FOV', 'use_outlier_detection')
        if self.config.has_option('FOV', 'outlier_iqr_factor'):
            self.outlier_iqr_factor = self.config.getfloat('FOV', 'outlier_iqr_factor')

        # 多线程设置
        self.num_threads = num_threads
        if self.config.has_option('Performance', 'num_threads'):
            self.num_threads = self.config.getint('Performance', 'num_threads')

        # 存储所有文件的FOV信息，用于离群值检测（线程安全）
        self.fov_data = []  # [(file_path, fov_width, fov_height, method)]
        self.fov_data_lock = threading.Lock()  # 用于保护fov_data的线程锁

    def _load_config(self, config_file: str = None) -> configparser.ConfigParser:
        """
        加载配置文件

        Args:
            config_file: 配置文件路径

        Returns:
            配置对象
        """
        config = configparser.ConfigParser()

        if config_file and Path(config_file).exists():
            config.read(config_file, encoding='utf-8')
        elif Path('config.ini').exists():
            config.read('config.ini', encoding='utf-8')

        return config

    def calculate_fov(self, header, data_shape) -> Tuple[float, float, str]:
        """
        计算FOV宽高（角分）

        Args:
            header: FITS header
            data_shape: 数据形状 (height, width)

        Returns:
            (fov_width_arcmin, fov_height_arcmin, method) 或 (None, None, error_msg)
        """
        if data_shape is None or len(data_shape) < 2:
            return None, None, "无法获取图像尺寸"

        height, width = data_shape[-2], data_shape[-1]

        # 方法1: 使用CDELT1/CDELT2（度/像素）
        if 'CDELT1' in header and 'CDELT2' in header:
            cdelt1 = abs(header['CDELT1'])  # 度/像素
            cdelt2 = abs(header['CDELT2'])

            if cdelt1 > 0 and cdelt2 > 0:
                fov_width = width * cdelt1 * 60  # 转换为角分
                fov_height = height * cdelt2 * 60
                return fov_width, fov_height, "CDELT1/CDELT2"

        # 方法2: 使用CD矩阵
        if 'CD1_1' in header and 'CD2_2' in header:
            cd1_1 = abs(header['CD1_1'])
            cd2_2 = abs(header['CD2_2'])

            if cd1_1 > 0 and cd2_2 > 0:
                fov_width = width * cd1_1 * 60
                fov_height = height * cd2_2 * 60
                return fov_width, fov_height, "CD矩阵"

        # 方法3: 使用PIXSCALE（角秒/像素）
        if 'PIXSCALE' in header:
            pixscale = header['PIXSCALE']
            if pixscale > 0:
                fov_width = width * pixscale / 60  # 角秒转角分
                fov_height = height * pixscale / 60
                return fov_width, fov_height, "PIXSCALE"

        # 方法4: 使用SECPIX（角秒/像素，某些FITS使用此关键字）
        if 'SECPIX' in header:
            secpix = header['SECPIX']
            if secpix > 0:
                fov_width = width * secpix / 60
                fov_height = height * secpix / 60
                return fov_width, fov_height, "SECPIX"

        return None, None, "无法计算FOV"

    def detect_fov_outliers(self) -> Dict[str, List]:
        """
        使用IQR方法检测FOV离群值

        Returns:
            包含离群文件信息的字典
        """
        if len(self.fov_data) < 3:
            # 样本太少，无法进行离群值检测
            return {'outliers': [], 'stats': None}

        # 提取FOV宽度和高度
        fov_widths = [item[1] for item in self.fov_data]
        fov_heights = [item[2] for item in self.fov_data]

        # 计算统计量
        q1_width = np.percentile(fov_widths, 25)
        q3_width = np.percentile(fov_widths, 75)
        iqr_width = q3_width - q1_width

        q1_height = np.percentile(fov_heights, 25)
        q3_height = np.percentile(fov_heights, 75)
        iqr_height = q3_height - q1_height

        median_width = np.median(fov_widths)
        median_height = np.median(fov_heights)
        mean_width = np.mean(fov_widths)
        mean_height = np.mean(fov_heights)

        # 计算离群值边界
        lower_bound_width = q1_width - self.outlier_iqr_factor * iqr_width
        upper_bound_width = q3_width + self.outlier_iqr_factor * iqr_width

        lower_bound_height = q1_height - self.outlier_iqr_factor * iqr_height
        upper_bound_height = q3_height + self.outlier_iqr_factor * iqr_height

        # 检测离群值
        outliers = []
        for file_path, fov_width, fov_height, method in self.fov_data:
            is_outlier = False
            reason = []

            if fov_width < lower_bound_width:
                is_outlier = True
                reason.append(f"宽度 {fov_width:.2f}′ < 下界 {lower_bound_width:.2f}′")
            elif fov_width > upper_bound_width:
                is_outlier = True
                reason.append(f"宽度 {fov_width:.2f}′ > 上界 {upper_bound_width:.2f}′")

            if fov_height < lower_bound_height:
                is_outlier = True
                reason.append(f"高度 {fov_height:.2f}′ < 下界 {lower_bound_height:.2f}′")
            elif fov_height > upper_bound_height:
                is_outlier = True
                reason.append(f"高度 {fov_height:.2f}′ > 上界 {upper_bound_height:.2f}′")

            if is_outlier:
                outliers.append({
                    'file': str(file_path),
                    'fov_width': fov_width,
                    'fov_height': fov_height,
                    'method': method,
                    'reason': '; '.join(reason)
                })

        stats = {
            'count': len(self.fov_data),
            'width': {
                'median': median_width,
                'mean': mean_width,
                'q1': q1_width,
                'q3': q3_width,
                'iqr': iqr_width,
                'lower_bound': lower_bound_width,
                'upper_bound': upper_bound_width
            },
            'height': {
                'median': median_height,
                'mean': mean_height,
                'q1': q1_height,
                'q3': q3_height,
                'iqr': iqr_height,
                'lower_bound': lower_bound_height,
                'upper_bound': upper_bound_height
            }
        }

        return {'outliers': outliers, 'stats': stats}

    def check_file(self, file_path: Path) -> List[Dict]:
        """
        检查单个FITS文件
        
        Args:
            file_path: FITS文件路径
            
        Returns:
            问题列表，每个问题是一个字典
        """
        issues = []
        
        # 检查1: 文件是否可读取
        try:
            with fits.open(file_path) as hdul:
                # 检查2: 数据是否有非法值
                for i, hdu in enumerate(hdul):
                    if hdu.data is not None:
                        # 检查NaN值
                        if np.isnan(hdu.data).any():
                            issues.append({
                                'file': str(file_path),
                                'type': '数据异常',
                                'detail': f'HDU {i} 包含 NaN 值',
                                'severity': 'warning'
                            })
                        
                        # 检查Inf值
                        if np.isinf(hdu.data).any():
                            issues.append({
                                'file': str(file_path),
                                'type': '数据异常',
                                'detail': f'HDU {i} 包含 Inf 值',
                                'severity': 'warning'
                            })
                
                # 检查3: FOV信息
                primary_header = hdul[0].header
                fov_keywords = ['CDELT1', 'CDELT2', 'CD1_1', 'CD2_2', 'PIXSCALE', 'SECPIX']
                has_fov_info = any(key in primary_header for key in fov_keywords)

                if not has_fov_info:
                    issues.append({
                        'file': str(file_path),
                        'type': 'FOV信息缺失',
                        'detail': f'缺少FOV相关关键字 ({", ".join(fov_keywords)})',
                        'severity': 'warning'
                    })
                else:
                    # 检查FOV值是否合理
                    for key in fov_keywords:
                        if key in primary_header:
                            value = primary_header[key]
                            if isinstance(value, (int, float)):
                                if value == 0 or np.isnan(value) or np.isinf(value):
                                    issues.append({
                                        'file': str(file_path),
                                        'type': 'FOV信息异常',
                                        'detail': f'{key} = {value} (值异常)',
                                        'severity': 'warning'
                                    })

                    # 检查4: 计算FOV宽高（先收集数据，稍后进行离群值检测）
                    data_shape = None
                    for hdu in hdul:
                        if hdu.data is not None:
                            data_shape = hdu.data.shape
                            break

                    if data_shape is not None:
                        fov_width, fov_height, method = self.calculate_fov(primary_header, data_shape)

                        if fov_width is None:
                            issues.append({
                                'file': str(file_path),
                                'type': 'FOV计算失败',
                                'detail': f'{method}',
                                'severity': 'warning'
                            })
                        else:
                            # 收集FOV数据用于后续离群值检测（线程安全）
                            with self.fov_data_lock:
                                self.fov_data.append((file_path, fov_width, fov_height, method))
                
        except Exception as e:
            issues.append({
                'file': str(file_path),
                'type': '文件读取失败',
                'detail': str(e),
                'severity': 'error'
            })
        
        return issues
    
    def scan_directory(self) -> List[Dict]:
        """
        扫描目录中的所有FITS文件（多线程）

        Returns:
            所有问题的列表
        """
        if not self.root_dir.exists():
            print(f"错误: 目录不存在: {self.root_dir}")
            return []

        print(f"开始扫描目录: {self.root_dir}")
        print(f"使用 {self.num_threads} 个线程进行检测")
        print("-" * 80)

        all_issues = []
        fits_extensions = ['.fits', '.fit', '.fts']

        # 收集所有FITS文件路径
        all_files = []
        for ext in fits_extensions:
            all_files.extend(self.root_dir.rglob(f'*{ext}'))

        file_count = len(all_files)
        print(f"找到 {file_count} 个FITS文件")

        if file_count == 0:
            print("未找到FITS文件")
            return []

        # 使用线程池进行多线程检测
        completed_count = 0
        completed_lock = threading.Lock()

        def check_and_report(file_path):
            """检查单个文件并报告进度"""
            nonlocal completed_count
            issues = self.check_file(file_path)

            with completed_lock:
                completed_count += 1
                print(f"进度: [{completed_count}/{file_count}] {file_path.name}")

            return issues

        # 第一遍：使用多线程检查所有文件，收集基本问题和FOV数据
        with ThreadPoolExecutor(max_workers=self.num_threads) as executor:
            # 提交所有任务
            future_to_file = {executor.submit(check_and_report, file_path): file_path
                             for file_path in all_files}

            # 收集结果
            for future in as_completed(future_to_file):
                try:
                    issues = future.result()
                    all_issues.extend(issues)
                except Exception as e:
                    file_path = future_to_file[future]
                    print(f"错误: 检查文件 {file_path} 时发生异常: {e}")
                    all_issues.append({
                        'file': str(file_path),
                        'type': '检查异常',
                        'detail': str(e),
                        'severity': 'error'
                    })

        print("-" * 80)
        print(f"共检查了 {file_count} 个FITS文件")

        # 第二遍：如果启用离群值检测，检测FOV离群值
        if self.use_outlier_detection and len(self.fov_data) > 0:
            print("\n正在进行FOV离群值检测...")
            outlier_result = self.detect_fov_outliers()

            if outlier_result['stats']:
                stats = outlier_result['stats']
                print(f"FOV统计信息:")
                print(f"  样本数量: {stats['count']}")
                print(f"  宽度中位数: {stats['width']['median']:.2f}′")
                print(f"  高度中位数: {stats['height']['median']:.2f}′")
                print(f"  宽度范围: [{stats['width']['lower_bound']:.2f}′, {stats['width']['upper_bound']:.2f}′]")
                print(f"  高度范围: [{stats['height']['lower_bound']:.2f}′, {stats['height']['upper_bound']:.2f}′]")
                print(f"  发现 {len(outlier_result['outliers'])} 个FOV离群值")

                # 将离群值添加到问题列表
                for outlier in outlier_result['outliers']:
                    fov_width_deg = outlier['fov_width'] / 60
                    fov_height_deg = outlier['fov_height'] / 60
                    all_issues.append({
                        'file': outlier['file'],
                        'type': 'FOV离群值',
                        'detail': f"FOV: {outlier['fov_width']:.2f}′ × {outlier['fov_height']:.2f}′ ({fov_width_deg:.4f}° × {fov_height_deg:.4f}°) - {outlier['reason']} (计算方法: {outlier['method']})",
                        'severity': 'warning'
                    })
            else:
                print(f"样本数量不足（{len(self.fov_data)}），跳过离群值检测")

        return all_issues
    
    def generate_report(self, issues: List[Dict]) -> str:
        """
        生成检查报告
        
        Args:
            issues: 问题列表
            
        Returns:
            报告文本
        """
        report_lines = []
        report_lines.append("=" * 80)
        report_lines.append("FITS文件检查报告")
        report_lines.append(f"检查时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        report_lines.append(f"检查目录: {self.root_dir}")
        report_lines.append("=" * 80)
        report_lines.append("")

        # 添加FOV统计信息
        if len(self.fov_data) > 0:
            outlier_result = self.detect_fov_outliers()
            if outlier_result['stats']:
                stats = outlier_result['stats']
                report_lines.append("【FOV统计信息】")
                report_lines.append("-" * 80)
                report_lines.append(f"样本数量: {stats['count']}")
                report_lines.append(f"宽度统计:")
                report_lines.append(f"  中位数: {stats['width']['median']:.2f}′ ({stats['width']['median']/60:.4f}°)")
                report_lines.append(f"  平均值: {stats['width']['mean']:.2f}′ ({stats['width']['mean']/60:.4f}°)")
                report_lines.append(f"  四分位数: Q1={stats['width']['q1']:.2f}′, Q3={stats['width']['q3']:.2f}′")
                report_lines.append(f"  正常范围: [{stats['width']['lower_bound']:.2f}′, {stats['width']['upper_bound']:.2f}′]")
                report_lines.append(f"高度统计:")
                report_lines.append(f"  中位数: {stats['height']['median']:.2f}′ ({stats['height']['median']/60:.4f}°)")
                report_lines.append(f"  平均值: {stats['height']['mean']:.2f}′ ({stats['height']['mean']/60:.4f}°)")
                report_lines.append(f"  四分位数: Q1={stats['height']['q1']:.2f}′, Q3={stats['height']['q3']:.2f}′")
                report_lines.append(f"  正常范围: [{stats['height']['lower_bound']:.2f}′, {stats['height']['upper_bound']:.2f}′]")
                report_lines.append(f"离群值检测方法: IQR (四分位距) × {self.outlier_iqr_factor}")
                report_lines.append("")

        if not issues:
            report_lines.append("✓ 未发现问题，所有文件正常！")
        else:
            # 按严重程度分类
            errors = [i for i in issues if i['severity'] == 'error']
            warnings = [i for i in issues if i['severity'] == 'warning']

            report_lines.append(f"发现 {len(issues)} 个问题:")
            report_lines.append(f"  - 错误: {len(errors)}")
            report_lines.append(f"  - 警告: {len(warnings)}")
            report_lines.append("")

            # 按问题类型分组
            from collections import defaultdict
            issues_by_type = defaultdict(list)
            for issue in issues:
                issues_by_type[issue['type']].append(issue)

            # 定义问题类型的显示顺序和中文名称
            issue_type_order = [
                ('文件读取错误', '文件读取错误'),
                ('数据异常', '数据异常（NaN/Inf）'),
                ('FOV信息缺失', 'FOV信息缺失'),
                ('FOV信息异常', 'FOV信息异常'),
                ('FOV计算失败', 'FOV计算失败'),
                ('FOV离群值', 'FOV离群值'),
            ]

            # 按问题类型输出
            for issue_type, display_name in issue_type_order:
                if issue_type in issues_by_type:
                    type_issues = issues_by_type[issue_type]

                    # 按严重程度分类
                    type_errors = [i for i in type_issues if i['severity'] == 'error']
                    type_warnings = [i for i in type_issues if i['severity'] == 'warning']

                    # 输出该类型的问题
                    report_lines.append(f"【{display_name}】")
                    report_lines.append("-" * 80)
                    report_lines.append(f"共 {len(type_issues)} 个问题 (错误: {len(type_errors)}, 警告: {len(type_warnings)})")
                    report_lines.append("")

                    # 按文件分组显示
                    files_with_issues = defaultdict(list)
                    for issue in type_issues:
                        files_with_issues[issue['file']].append(issue)

                    for file_path in sorted(files_with_issues.keys()):
                        file_issues = files_with_issues[file_path]
                        report_lines.append(f"文件: {file_path}")
                        for issue in file_issues:
                            severity_mark = "❌" if issue['severity'] == 'error' else "⚠️"
                            report_lines.append(f"  {severity_mark} {issue['detail']}")
                        report_lines.append("")

            # 列出所有有问题的文件路径（汇总）
            report_lines.append("【有问题的文件汇总】")
            report_lines.append("-" * 80)
            problem_files = sorted(set(issue['file'] for issue in issues))
            report_lines.append(f"共 {len(problem_files)} 个文件存在问题:")
            report_lines.append("")
            for i, file_path in enumerate(problem_files, 1):
                # 统计该文件的问题数
                file_issue_count = len([iss for iss in issues if iss['file'] == file_path])
                file_error_count = len([iss for iss in issues if iss['file'] == file_path and iss['severity'] == 'error'])
                file_warning_count = len([iss for iss in issues if iss['file'] == file_path and iss['severity'] == 'warning'])

                status = f"({file_issue_count}个问题"
                if file_error_count > 0:
                    status += f", {file_error_count}个错误"
                if file_warning_count > 0:
                    status += f", {file_warning_count}个警告"
                status += ")"

                report_lines.append(f"{i}. {file_path} {status}")
        
        report_lines.append("")
        report_lines.append("=" * 80)
        
        return "\n".join(report_lines)
    
    def run(self, save_report: bool = True) -> None:
        """
        运行检查并生成报告

        Args:
            save_report: 是否保存报告到文件
        """
        issues = self.scan_directory()
        report = self.generate_report(issues)

        print("\n" + report)

        if save_report:
            # 从配置文件读取报告文件名格式
            report_filename = "fits_check_report.txt"
            if self.config.has_option('Output', 'report_filename'):
                template = self.config.get('Output', 'report_filename')
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                report_filename = template.replace('{timestamp}', timestamp)

            # 从配置文件读取报告目录
            report_dir = Path('.')
            if self.config.has_option('Paths', 'report_directory'):
                dir_path = self.config.get('Paths', 'report_directory')
                if dir_path:
                    report_dir = Path(dir_path)
                    report_dir.mkdir(parents=True, exist_ok=True)

            report_file = report_dir / report_filename
            with open(report_file, 'w', encoding='utf-8') as f:
                f.write(report)
            print(f"\n报告已保存到: {report_file.absolute()}")


def main():
    """主函数"""
    parser = argparse.ArgumentParser(
        description='FITS图像文件检查工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python fits_checker.py                    # 使用默认目录 F:\\template
  python fits_checker.py -d D:\\fits_data   # 指定检查目录
  python fits_checker.py --no-save          # 不保存报告文件
  python fits_checker.py -c custom.ini      # 使用自定义配置文件
  python fits_checker.py -t 8               # 使用8个线程
        """
    )

    parser.add_argument(
        '-d', '--directory',
        default=None,
        help='要检查的目录路径 (默认: F:\\template 或配置文件中的设置)'
    )

    parser.add_argument(
        '-c', '--config',
        default=None,
        help='配置文件路径 (默认: config.ini)'
    )

    parser.add_argument(
        '-t', '--threads',
        type=int,
        default=None,
        help='线程数 (默认: 4 或配置文件中的设置)'
    )

    parser.add_argument(
        '--no-save',
        action='store_true',
        help='不保存报告到文件'
    )

    args = parser.parse_args()

    # 确定检查目录
    check_dir = r'F:\template'
    if args.directory:
        check_dir = args.directory
    else:
        # 尝试从配置文件读取
        config = configparser.ConfigParser()
        config_file = args.config if args.config else 'config.ini'
        if Path(config_file).exists():
            config.read(config_file, encoding='utf-8')
            if config.has_option('Paths', 'check_directory'):
                check_dir = config.get('Paths', 'check_directory')

    # 确定线程数
    num_threads = 4
    if args.threads:
        num_threads = args.threads
    else:
        # 尝试从配置文件读取
        config = configparser.ConfigParser()
        config_file = args.config if args.config else 'config.ini'
        if Path(config_file).exists():
            config.read(config_file, encoding='utf-8')
            if config.has_option('Performance', 'num_threads'):
                num_threads = config.getint('Performance', 'num_threads')

    checker = FITSChecker(check_dir, config_file=args.config, num_threads=num_threads)
    checker.run(save_report=not args.no_save)


if __name__ == '__main__':
    main()

